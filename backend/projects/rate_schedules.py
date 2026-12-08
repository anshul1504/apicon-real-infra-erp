"""Government SOR editions and client BOQ rates: independently approved, versioned and frozen.

SOR is a rate reference, never an automatic client-price override. Every BOQ retains its agreed unit rate and basis.
"""
from decimal import Decimal,ROUND_HALF_UP
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from core.models import LegalEntity,Project
from core.services import DomainError,check_version,next_document_no,business_date
from procurement.receipts import require,evidence
from workflow import engine
from .models import ScheduleOfRates,SorLine,WorkItem,BillOfQuantities,BoqLine,ClientAgreement
from .tenders import changed,normal
from .work_catalogue import work_snapshot

EDITABLE=('draft','returned','rejected')


def money(v):
    v=Decimal(v)
    if abs(v)>Decimal('9999999999999999.99'):raise DomainError('BOQ amount exceeds supported money precision',code='AMOUNT_OVERFLOW')
    return v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
def selectable(work,entity):
    work=WorkItem.objects.select_related('category','uom','parent').get(pk=work.pk)
    if work.entity_id!=entity.pk or work.status!='approved' or work.category.status!='active':raise DomainError('Select a current approved work entry in this entity',code='WORK_NOT_SELECTABLE')
    if not work.uom.is_active:raise DomainError('Work UOM is inactive',code='INVALID_UOM')
    return work


def sor_validate(obj):
    obj.edition_key=normal(obj.edition_code)
    if not obj.edition_key or not obj.publication_ref.strip() or not obj.publisher.strip() or not obj.region.strip():raise DomainError('SOR edition, issuing department, region and publication reference are required')
    if ScheduleOfRates.objects.filter(entity_id=obj.entity_id,edition_key=obj.edition_key).exclude(family=obj.family).exists():raise DomainError('SOR edition code belongs to another family',code='DUPLICATE_SOR_EDITION',status=409)
    if obj.revision and (not obj.revision_reason.strip() or obj.edition_key!=obj.supersedes.edition_key):raise DomainError('Keep the SOR edition code and explain the revised publication',code='SOR_REVISION_REASON_REQUIRED')


def sor_lines(obj,lines):
    if not lines or len(lines)>1000:raise DomainError('Enter 1–1000 SOR items')
    obj.lines.all().delete();seen=set()
    for ln in lines:
        w=selectable(ln['work'],obj.entity)
        if w.family in seen:raise DomainError('A work family occurs twice in the SOR',code='DUPLICATE_SOR_WORK')
        seen.add(w.family)
        if ln['rate']<0 or not ln['rate_basis'].strip():raise DomainError('Each SOR line needs a non-negative rate and explicit rate basis')
        SorLine.objects.create(sor=obj,work=w,rate=ln['rate'],rate_basis=ln['rate_basis'],work_snapshot=work_snapshot(w))


@transaction.atomic
def sor_create(user,entity,*,lines,authz,**data):
    entity=LegalEntity.objects.select_for_update().get(pk=entity.pk)
    obj=ScheduleOfRates(org_id=entity.org_id,entity=entity,created_by=user,updated_by=user,**data);require(authz,obj,'create_draft');sor_validate(obj)
    obj.document_no=next_document_no(entity,'SOR');obj.save();sor_lines(obj,lines);changed(obj,user,'create');return obj


@transaction.atomic
def sor_update(user,sor,version,*,lines=None,authz,**data):
    LegalEntity.objects.select_for_update().get(pk=sor.entity_id)
    obj=ScheduleOfRates.objects.select_for_update().get(pk=sor.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Published SOR rates require a new revision',code='NOT_EDITABLE',status=409)
    if ScheduleOfRates.objects.filter(family=obj.family,status__in=['draft','returned','in_review']).exclude(pk=obj.pk).exists():raise DomainError('Another SOR revision is open',code='OPEN_SOR_REVISION',status=409)
    for k,v in data.items():setattr(obj,k,v)
    sor_validate(obj)
    if lines is not None:sor_lines(obj,lines)
    changed(obj,user,'update',obj.revision_reason);return obj


@transaction.atomic
def sor_revise(user,sor,version,*,reason,authz):
    LegalEntity.objects.select_for_update().get(pk=sor.entity_id)
    source=ScheduleOfRates.objects.select_for_update().get(pk=sor.pk);check_version(source,version);require(authz,source,'create_draft')
    if source.status not in ('approved','archived') or not reason.strip() or ScheduleOfRates.objects.filter(family=source.family,revision__gt=source.revision,status__in=['approved','archived','superseded']).exists():raise DomainError('Revise the current published/archived SOR with a reason')
    if ScheduleOfRates.objects.filter(family=source.family,status__in=['draft','returned','in_review']).exists():raise DomainError('Finish the open SOR revision first',code='OPEN_SOR_REVISION',status=409)
    revision=(ScheduleOfRates.objects.filter(family=source.family).aggregate(n=Max('revision'))['n'] or 0)+1
    obj=ScheduleOfRates.objects.create(org_id=source.org_id,entity_id=source.entity_id,family=source.family,revision=revision,supersedes=source,
        edition_code=source.edition_code,edition_key=source.edition_key,publisher=source.publisher,region=source.region,effective_from=source.effective_from,
        publication_ref=source.publication_ref,revision_reason=reason,notes=source.notes,created_by=user,updated_by=user,document_no=next_document_no(source.entity,'SOR'))
    for row in source.lines.all():SorLine.objects.create(sor=obj,work=row.work,rate=row.rate,rate_basis=row.rate_basis,work_snapshot=row.work_snapshot)
    changed(obj,user,'revise',reason);return obj


@transaction.atomic
def sor_transition(user,sor,action,version,note,authz):
    LegalEntity.objects.select_for_update().get(pk=sor.entity_id)
    obj=ScheduleOfRates.objects.select_for_update().get(pk=sor.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');sor_validate(obj)
        if not obj.lines.exists():raise DomainError('SOR has no items')
        for ln in obj.lines.select_related('work__category'):selectable(ln.work,obj.entity)
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach the published rate schedule / corrigendum',code='PROOF_REQUIRED')
        engine.submit(obj,user);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve':
            for ln in obj.lines.select_related('work__category'):selectable(ln.work,obj.entity)
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            for old in ScheduleOfRates.objects.select_for_update().filter(family=obj.family,status='approved').exclude(pk=obj.pk):old.status='superseded';changed(old,user,'superseded',obj.revision_reason)
            obj.status='approved';obj.approved_at=timezone.now()
        elif outcome in ('returned','rejected'):obj.status=outcome
    elif action=='archive' and obj.status=='approved':
        require(authz,obj,'archive')
        if not note.strip():raise DomainError('Archive reason required')
        obj.status='archived'
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid SOR transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


def agreement_lock(agreement):
    Project.objects.select_for_update().get(pk=agreement.project_id)
    LegalEntity.objects.select_for_update().get(pk=agreement.entity_id)
    return ClientAgreement.objects.select_for_update().get(pk=agreement.pk)


def boq_validate(obj):
    if obj.agreement.status!='approved':raise DomainError('An approved signed agreement is required',code='APPROVED_AGREEMENT_REQUIRED')
    if not obj.value_basis.strip() or obj.effective_date<obj.agreement.agreement_date:raise DomainError('Document the BOQ value basis and contractual rate-effective date on/after agreement',code='INVALID_BOQ_BASIS')
    if obj.revision and not obj.revision_reason.strip():raise DomainError('Explain the BOQ revision',code='BOQ_REVISION_REASON_REQUIRED')
    if obj.total!=obj.agreement.contract_value and not obj.reconciliation_note.strip():raise DomainError('Reconcile BOQ total to signed contract amount (tax, allowances or scope basis)',code='BOQ_CONTRACT_VARIANCE')


def boq_lines(obj,lines):
    if not lines or len(lines)>1000:raise DomainError('Enter 1–1000 client BOQ items')
    obj.lines.all().delete();seen=set();total=Decimal('0')
    for row in lines:
        w=selectable(row['work'],obj.entity);code_key=normal(row['code'])
        if not code_key or code_key in seen:raise DomainError('Client BOQ item codes must be distinct',code='DUPLICATE_BOQ_CODE')
        seen.add(code_key);sor=row.get('sor_line')
        if row['qty']<=0 or row['rate']<0 or not row['rate_basis'].strip():raise DomainError('Positive BOQ quantity, non-negative agreed rate and explicit basis required')
        snap={'work':work_snapshot(w),'rateSource':'client_agreement','agreedRate':f"{row['rate'].normalize():f}"}
        if sor:
            sor=SorLine.objects.select_related('sor','work').get(pk=sor.pk)
            if sor.work.uom_id!=w.uom_id:raise DomainError('SOR and BOQ work units differ; record an explicitly supported agreed unit rate instead',code='SOR_UOM_MISMATCH')
            if sor.sor.entity_id!=obj.entity_id or sor.sor.status not in ('approved','superseded') or sor.sor.effective_from>obj.effective_date or sor.work.family!=w.family:raise DomainError('SOR reference must be an approved, effective edition for this work family',code='INVALID_SOR_REFERENCE')
            snap['sor']={'lineId':str(sor.pk),'documentNo':sor.sor.document_no,'edition':sor.sor.edition_code,'revision':sor.sor.revision,
                'effectiveFrom':str(sor.sor.effective_from),'rate':f'{sor.rate.normalize():f}','basis':sor.rate_basis,'work':sor.work_snapshot}
        amount=money(row['qty']*row['rate']);total+=amount
        BoqLine.objects.create(boq=obj,code=row['code'],code_key=code_key,description=row['description'],work=w,sor_line=sor,
            qty=row['qty'],rate=row['rate'],amount=amount,rate_basis=row['rate_basis'],snapshot=snap)
    obj.total=money(total)


@transaction.atomic
def boq_create(user,agreement,version,*,lines,authz,**data):
    agreement=agreement_lock(agreement);check_version(agreement,version)
    obj=BillOfQuantities(org_id=agreement.org_id,entity_id=agreement.entity_id,project_id=agreement.project_id,agreement=agreement,created_by=user,updated_by=user,**data);require(authz,obj,'create_draft')
    if BillOfQuantities.objects.filter(agreement=agreement).exists():raise DomainError('Continue or revise the existing BOQ family',code='BOQ_EXISTS',status=409)
    obj.document_no=next_document_no(agreement.entity,'BOQ');obj.save();boq_lines(obj,lines);boq_validate(obj);changed(obj,user,'create');return obj


@transaction.atomic
def boq_update(user,boq,version,*,lines=None,authz,**data):
    agreement_lock(boq.agreement);obj=BillOfQuantities.objects.select_for_update().get(pk=boq.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Signed BOQ terms require a reviewed new revision',code='NOT_EDITABLE',status=409)
    if BillOfQuantities.objects.filter(agreement=obj.agreement,status__in=['draft','returned','in_review']).exclude(pk=obj.pk).exists():raise DomainError('Another BOQ revision is open',code='OPEN_BOQ_REVISION',status=409)
    for k,v in data.items():setattr(obj,k,v)
    if lines is not None:boq_lines(obj,lines)
    boq_validate(obj);changed(obj,user,'update',obj.revision_reason);return obj


@transaction.atomic
def boq_revise(user,boq,version,*,reason,authz):
    agreement_lock(boq.agreement);source=BillOfQuantities.objects.select_for_update().get(pk=boq.pk);check_version(source,version);require(authz,source,'create_draft')
    if source.status!='approved' or not reason.strip():raise DomainError('Revise the current approved BOQ with a reason')
    if BillOfQuantities.objects.filter(agreement=source.agreement,status__in=['draft','returned','in_review']).exists():raise DomainError('Finish the open BOQ revision first',code='OPEN_BOQ_REVISION',status=409)
    revision=(BillOfQuantities.objects.filter(agreement=source.agreement).aggregate(n=Max('revision'))['n'] or 0)+1
    obj=BillOfQuantities.objects.create(org_id=source.org_id,entity_id=source.entity_id,project_id=source.project_id,agreement=source.agreement,revision=revision,supersedes=source,
        effective_date=source.effective_date,revision_reason=reason,value_basis=source.value_basis,reconciliation_note=source.reconciliation_note,total=source.total,
        created_by=user,updated_by=user,document_no=next_document_no(source.entity,'BOQ'))
    for ln in source.lines.all():BoqLine.objects.create(boq=obj,code=ln.code,code_key=ln.code_key,description=ln.description,work=ln.work,sor_line=ln.sor_line,
        qty=ln.qty,rate=ln.rate,amount=ln.amount,rate_basis=ln.rate_basis,snapshot=ln.snapshot)
    changed(obj,user,'revise',reason);return obj


@transaction.atomic
def boq_transition(user,boq,action,version,note,authz):
    agreement_lock(boq.agreement);obj=BillOfQuantities.objects.select_for_update().get(pk=boq.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');boq_validate(obj)
        if not obj.lines.exists():raise DomainError('BOQ has no items')
        for ln in obj.lines.select_related('work__category'):selectable(ln.work,obj.entity)
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach the signed BOQ / approved variation',code='PROOF_REQUIRED')
        engine.submit(obj,user,amount=obj.total);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve':
            boq_validate(obj)
            for ln in obj.lines.select_related('work__category'):selectable(ln.work,obj.entity)
            if obj.total!=obj.agreement.contract_value and not note.strip():raise DomainError('Checker must confirm reconciliation to signed contract amount',code='BOQ_CONTRACT_VARIANCE')
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome=='approved':
            for old in BillOfQuantities.objects.select_for_update().filter(agreement=obj.agreement,status='approved').exclude(pk=obj.pk):old.status='superseded';changed(old,user,'superseded',obj.revision_reason)
            obj.status='approved';obj.approved_at=timezone.now()
        elif outcome in ('returned','rejected'):obj.status=outcome
    elif action=='cancel' and obj.status in EDITABLE:
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid BOQ transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj
