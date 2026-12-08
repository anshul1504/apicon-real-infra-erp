"""EMD / performance BG / security deposit custody, independent confirmations and immutable exposure history.

Manual contract/bank evidence controls dates and amounts. This register does not fabricate cash or GL postings.
Lock order follows tenders: project -> legal entity -> tender -> security -> change request.
"""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from core.models import Project,LegalEntity
from core.services import DomainError,check_version,next_document_no,business_date,emit
from procurement.receipts import require,evidence
from workflow import engine
from .models import Tender,ClientAgreement,ContractSecurity,SecurityAction,SecurityEvent,SecurityAlert
from .tenders import normal,changed

EDITABLE=('draft','returned','rejected')
ZERO=Decimal('0')
KINDS=('emd','performance_bg','security_deposit')
FORMS=('bank_guarantee','cash','fdr')


def q(v):return f'{Decimal(v).normalize():f}'
def held(obj):
    # Draft / rejected custody proposals have no confirmed exposure event yet.
    if obj.status not in ('active','released','invoked','closed'):return ZERO
    return obj.amount-obj.released_amount-obj.invoked_amount

def root_lock(tender):
    Project.objects.select_for_update().get(pk=tender.project_id)
    LegalEntity.objects.select_for_update().get(pk=tender.entity_id)
    return Tender.objects.select_for_update().get(pk=tender.pk)


def snapshot(obj):
    return {'amount':q(obj.amount),'held':q(held(obj)),'released':q(obj.released_amount),'invoked':q(obj.invoked_amount),
        'expiryDate':str(obj.expiry_date) if obj.expiry_date else None,'claimDeadline':str(obj.claim_deadline) if obj.claim_deadline else None,
        'returnDueDate':str(obj.return_due_date) if obj.return_due_date else None,'instrumentNo':obj.instrument_no,'bank':obj.bank,'status':obj.status}


def dates(issue,expiry,claim,due,form):
    if form=='bank_guarantee' and expiry is None:raise DomainError('Bank guarantee validity expiry is required',code='EXPIRY_REQUIRED')
    if form=='bank_guarantee' and claim is None:raise DomainError('Record the claim deadline from the bank instrument',code='CLAIM_DEADLINE_REQUIRED')
    if not expiry and not due:raise DomainError('Record validity expiry or the contractually expected return date',code='DEADLINE_REQUIRED')
    if expiry and expiry<issue or due and due<issue or claim and (not expiry or claim<expiry):
        raise DomainError('Check issue, validity, claim and expected return dates',code='INVALID_DATES')


def validate(obj):
    if obj.kind not in KINDS or obj.form not in FORMS or obj.amount<=0:raise DomainError('Select a security type, form and positive amount')
    obj.instrument_key=normal(obj.instrument_no);obj.bank_key=normal(obj.bank)
    if not obj.instrument_key or not obj.bank_key or not obj.custodian.strip():raise DomainError('Instrument reference, issuing/remitting bank and custodian are required')
    if obj.issue_date>business_date():raise DomainError('Issue date cannot be in the future',code='INVALID_DATES')
    dates(obj.issue_date,obj.expiry_date,obj.claim_deadline,obj.return_due_date,obj.form)
    if obj.kind=='performance_bg' and obj.form!='bank_guarantee':raise DomainError('Performance BG must be a bank guarantee',code='INVALID_SECURITY_FORM')
    if obj.kind=='emd':
        if obj.agreement_id:raise DomainError('EMD belongs to its tender, not a signed agreement')
        if obj.tender.result_date and obj.issue_date>obj.tender.result_date:raise DomainError('EMD issue cannot follow the tender result',code='INVALID_DATES')
    elif not obj.agreement_id or obj.agreement.tender_id!=obj.tender_id or obj.agreement.status!='approved':
        raise DomainError('Performance BG / security deposit requires this tender’s approved client agreement',code='APPROVED_AGREEMENT_REQUIRED')
    if ContractSecurity.objects.filter(entity_id=obj.entity_id,bank_key=obj.bank_key,instrument_key=obj.instrument_key).exclude(pk=obj.pk).exists():
        raise DomainError('This bank/instrument reference already exists in the legal entity',code='DUPLICATE_SECURITY',status=409)
    obj.beneficiary=obj.tender.authority


@transaction.atomic
def create(user,tender,authz,**data):
    tender=root_lock(tender)
    obj=ContractSecurity(org_id=tender.org_id,entity_id=tender.entity_id,project_id=tender.project_id,tender=tender,created_by=user,updated_by=user,**data)
    require(authz,obj,'create_draft')
    validate(obj);obj.document_no=next_document_no(tender.entity,'SEC');changed(obj,user,'create');return obj


@transaction.atomic
def update(user,instrument,version,authz,**data):
    root_lock(instrument.tender);obj=ContractSecurity.objects.select_for_update().get(pk=instrument.pk)
    check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Approved instrument terms change only through a checked request',code='NOT_EDITABLE',status=409)
    for k,v in data.items():setattr(obj,k,v)
    validate(obj);changed(obj,user,'update');return obj


@transaction.atomic
def transition(user,instrument,action,version,note,authz):
    root_lock(instrument.tender);obj=ContractSecurity.objects.select_for_update().get(pk=instrument.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');validate(obj)
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach the bank instrument / deposit confirmation',code='PROOF_REQUIRED')
        engine.submit(obj,user,amount=obj.amount);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            obj.status='active';SecurityEvent.objects.create(instrument=obj,source_key=f'security:{obj.pk}:activate',kind='activate',delta=obj.amount,
                snapshot={'before':None,'after':snapshot(obj)},actor=user)
        elif outcome in ('returned','rejected'):obj.status=outcome
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid security transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


def validate_action(obj,instrument):
    if instrument.status!='active' or held(instrument)<=0:raise DomainError('Security has no active outstanding exposure',code='SECURITY_NOT_ACTIVE',status=409)
    obj.reference_key=normal(obj.reference)
    if not obj.reference_key or not obj.reason.strip():raise DomainError('Confirmation/amendment reference and findings are required')
    if not instrument.issue_date<=obj.action_date<=business_date():raise DomainError('Action date must be actual, on/after instrument issue',code='INVALID_DATES')
    if SecurityAction.objects.filter(instrument=instrument,status__in=['draft','returned','in_review']).exclude(pk=obj.pk).exists():
        raise DomainError('Finish the pending change before starting another',code='OPEN_SECURITY_ACTION',status=409)
    if SecurityAction.objects.filter(instrument=instrument,reference_key=obj.reference_key).exclude(pk=obj.pk).exists():
        raise DomainError('This confirmation/amendment reference is already recorded',code='DUPLICATE_SECURITY_REFERENCE',status=409)
    if obj.kind=='renew':
        if obj.amount!=0:raise DomainError('A renewal extends dates; amount changes require a separate replacement instrument')
        expiry=obj.expiry_date or instrument.expiry_date;claim=obj.claim_deadline or instrument.claim_deadline;due=obj.return_due_date or instrument.return_due_date
        dates(instrument.issue_date,expiry,claim,due,instrument.form)
        later=bool(expiry and (not instrument.expiry_date or expiry>instrument.expiry_date) or due and (not instrument.return_due_date or due>instrument.return_due_date) or claim and (not instrument.claim_deadline or claim>instrument.claim_deadline))
        if not later or instrument.expiry_date and expiry<instrument.expiry_date or instrument.claim_deadline and claim<instrument.claim_deadline or instrument.return_due_date and due<instrument.return_due_date:
            raise DomainError('Renewal must extend at least one date and cannot shorten existing cover',code='INVALID_RENEWAL')
    elif obj.kind in ('release','invoke'):
        if obj.amount<=0 or obj.amount>held(instrument):raise DomainError('Confirmed amount exceeds outstanding security',code='EXCESS_SECURITY_MOVEMENT',status=409)
        if obj.expiry_date or obj.claim_deadline or obj.return_due_date:raise DomainError('Release/invocation cannot silently renew dates')
    else:raise DomainError('Select renew, release or invoke')


@transaction.atomic
def action_create(user,instrument,version,authz,**data):
    root_lock(instrument.tender);instrument=ContractSecurity.objects.select_for_update().get(pk=instrument.pk);check_version(instrument,version)
    obj=SecurityAction(org_id=instrument.org_id,entity_id=instrument.entity_id,project_id=instrument.project_id,instrument=instrument,created_by=user,updated_by=user,**data)
    require(authz,obj,'create_draft');validate_action(obj,instrument)
    obj.document_no=next_document_no(instrument.entity,'SECCH');changed(obj,user,'create');changed(instrument,user,'change_requested',obj.reason);return obj


@transaction.atomic
def action_update(user,request,version,authz,**data):
    root_lock(request.instrument.tender);instrument=ContractSecurity.objects.select_for_update().get(pk=request.instrument_id)
    obj=SecurityAction.objects.select_for_update().get(pk=request.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Change request cannot be edited',code='NOT_EDITABLE',status=409)
    if data.get('kind',obj.kind)!=obj.kind:raise DomainError('Change kind is fixed; cancel this draft to start another')
    for k,v in data.items():setattr(obj,k,v)
    validate_action(obj,instrument);changed(obj,user,'update');return obj


@transaction.atomic
def action_transition(user,request,action,version,note,authz):
    root_lock(request.instrument.tender);instrument=ContractSecurity.objects.select_for_update().get(pk=request.instrument_id)
    obj=SecurityAction.objects.select_for_update().get(pk=request.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');validate_action(obj,instrument)
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach bank/beneficiary confirmation before review',code='PROOF_REQUIRED')
        engine.submit(obj,user,amount=held(instrument) if obj.kind=='renew' else obj.amount);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve':
            validate_action(obj,instrument)
            if not note.strip():raise DomainError('Independent finance confirmation findings are required')
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            before=snapshot(instrument);delta=ZERO
            if obj.kind=='renew':
                for field in ['expiry_date','claim_deadline','return_due_date']:
                    if getattr(obj,field):setattr(instrument,field,getattr(obj,field))
            elif obj.kind=='release':instrument.released_amount+=obj.amount;delta=-obj.amount
            else:instrument.invoked_amount+=obj.amount;delta=-obj.amount
            if held(instrument)==0:instrument.status='released' if not instrument.invoked_amount else 'invoked' if not instrument.released_amount else 'closed'
            SecurityEvent.objects.create(instrument=instrument,action=obj,source_key=f'security_action:{obj.pk}',kind=obj.kind,delta=delta,
                snapshot={'before':before,'after':snapshot(instrument),'reference':obj.reference,'actionDate':str(obj.action_date),'reason':obj.reason},actor=user)
            obj.status='posted';changed(instrument,user,obj.kind,note)
        elif outcome in ('returned','rejected'):obj.status=outcome
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid change transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


def deadlines(obj,as_of=None):
    today=as_of or business_date();out=[]
    if obj.status!='active' or held(obj)<=0:return out
    for kind,date in [('validity',obj.expiry_date),('claim',obj.claim_deadline),('return',obj.return_due_date)]:
        if not date:continue
        days=(date-today).days
        level='overdue' if days<0 else 'today' if days==0 else next((f'due_{n}' for n in [7,30,60,90] if days<=n),'later')
        out.append({'kind':kind,'date':str(date),'days':days,'level':level})
    return out


def generate_alerts(as_of=None):
    today=as_of or business_date();count=0
    for pk in ContractSecurity.objects.filter(status='active').order_by('pk').values_list('pk',flat=True):
        with transaction.atomic():
            obj=ContractSecurity.objects.select_for_update().get(pk=pk)
            for due in deadlines(obj,today):
                if due['level']=='later':continue
                suffix=f":{today}" if due['level']=='overdue' else ''
                source=f"security-alert:{obj.pk}:{due['kind']}:{due['date']}:{due['level']}{suffix}"
                alert,created=SecurityAlert.objects.get_or_create(source_key=source,defaults={'instrument':obj,'kind':due['kind'],'deadline':due['date'],
                    'as_of':today,'level':due['level'],'exposure':held(obj)})
                if created:
                    emit('contract_security.expiry_alert',source,{'id':str(alert.pk),'instrumentId':str(obj.pk),'entityId':str(obj.entity_id),'projectId':str(obj.project_id),
                        'documentNo':obj.document_no,'kind':due['kind'],'deadline':due['date'],'level':due['level'],'exposure':q(held(obj)),'roles':['FINANCE_CHECKER','PROJECT_MANAGER','CONTRACTS_MAKER','PMO_PLANNER','AP_AR_MAKER']})
                    count+=1
    return count
