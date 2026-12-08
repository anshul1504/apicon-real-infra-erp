"""Locked tender authority -> observed bid/result -> independently approved client agreement.

All values are INR. This is a contract register, with no invented EMD/BG, BOQ or financial posting.
"""
import re
from zoneinfo import ZoneInfo
from django.db import transaction
from django.utils import timezone
from core.models import Project,LegalEntity
from core.services import DomainError,check_version,next_document_no,business_date,audit,bump,emit
from procurement.receipts import require,evidence
from workflow import engine
from .models import Tender,ClientAgreement

EDITABLE=('draft','returned','rejected')


def normal(v):return re.sub(r'[^A-Z0-9]','',v.upper())
def changed(obj,user,action,note=''):
    obj.save();bump(obj,user);audit(f'{obj.RESOURCE}.{action}',obj,actor=user,reason=note)
    emit(f'{obj.RESOURCE}.{action}',f'{obj.RESOURCE}:{obj.pk}:{obj.version}',{'id':str(obj.pk)})


def set_tender(obj,data):
    for k,v in data.items():setattr(obj,k,v)
    obj.nit_key=normal(obj.nit_no);obj.authority_key=normal(obj.authority)
    if not obj.nit_key or not obj.authority_key:raise DomainError('Enter a valid NIT and client authority')
    if obj.publication_date>business_date() or obj.submission_deadline.astimezone(ZoneInfo('Asia/Kolkata')).date()<obj.publication_date:
        raise DomainError('Publication and bid deadline dates are inconsistent',code='INVALID_DATES')
    if min(obj.estimated_value,obj.bid_value)<=0 or obj.completion_days<1:raise DomainError('Tender values and completion duration must be positive')
    if Tender.objects.filter(entity_id=obj.entity_id,authority_key=obj.authority_key,nit_key=obj.nit_key).exclude(pk=obj.pk).exists():
        raise DomainError('This authority NIT is already registered in the legal entity',code='DUPLICATE_NIT',status=409)


@transaction.atomic
def create(user,project,authz,**data):
    project=Project.objects.select_for_update().get(pk=project.pk)
    LegalEntity.objects.select_for_update().get(pk=project.entity_id)
    obj=Tender(org_id=project.org_id,entity_id=project.entity_id,project=project,created_by=user,updated_by=user)
    require(authz,obj,'create_draft')
    if project.status=='closed':raise DomainError('Closed projects cannot start a tender',code='PROJECT_CLOSED',status=409)
    set_tender(obj,data);obj.document_no=next_document_no(project.entity,'TND');changed(obj,user,'create');return obj


@transaction.atomic
def update(user,tender,version,authz,**data):
    Project.objects.select_for_update().get(pk=tender.project_id)
    LegalEntity.objects.select_for_update().get(pk=tender.entity_id)
    obj=Tender.objects.select_for_update().get(pk=tender.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Tender commercial terms are frozen after bid authority',code='NOT_EDITABLE',status=409)
    set_tender(obj,data);changed(obj,user,'update');return obj


def freeze(obj,stage,file_id,user):
    # File withdrawals also lock the file; freeze exact revision/checksum under the same lock.
    from files.models import FileObject
    from workflow.models import WorkflowInstance
    f=FileObject.objects.select_for_update().filter(pk=file_id,org_id=obj.org_id,owner_type=obj._meta.label_lower,owner_id=obj.pk,status='complete',is_removed=False,is_current=True).first()
    if not f:raise DomainError('Attach and select the supporting document for this action',code='PROOF_REQUIRED')
    inst=WorkflowInstance.objects.filter(object_type=obj._meta.label_lower,object_id=obj.pk,status='approved').order_by('-submitted_at').first()
    if not inst:raise DomainError('Approved bid authority is required',status=409)
    obj.evidence_snapshot={**obj.evidence_snapshot,stage:{'fileId':str(f.pk),'revision':f.revision,'checksum':f.checksum_sha256,'filename':f.filename}}
    audit('tender.proof_retained',obj,actor=user,reason=stage,data=obj.evidence_snapshot[stage])


@transaction.atomic
def transition(user,tender,action,version,note,authz,**data):
    Project.objects.select_for_update().get(pk=tender.project_id)
    LegalEntity.objects.select_for_update().get(pk=tender.entity_id)
    obj=Tender.objects.select_for_update().get(pk=tender.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit')
        if obj.submission_deadline<=timezone.now():raise DomainError('Bid deadline has passed',code='BID_DEADLINE_PASSED')
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach the NIT and bid basis before approval',code='PROOF_REQUIRED')
        engine.submit(obj,user,amount=obj.bid_value);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve' and obj.submission_deadline<=timezone.now():raise DomainError('Bid deadline has passed',code='BID_DEADLINE_PASSED')
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome in ('approved','returned','rejected'):obj.status=outcome
    elif action=='record_bid' and obj.status=='approved':
        require(authz,obj,'edit_draft');at=data.get('bid_submitted_at');ref=data.get('bid_reference','').strip()
        if not at or not ref or at>timezone.now() or at>obj.submission_deadline or at.astimezone(ZoneInfo('Asia/Kolkata')).date()<obj.publication_date:
            raise DomainError('Record the actual portal acknowledgement and submission time within the bid window',code='INVALID_BID_SUBMISSION')
        freeze(obj,'bid',data.get('proof_file'),user);obj.bid_reference=ref;obj.bid_submitted_at=at;obj.status='bid_submitted'
    elif action in ('won','lost') and obj.status=='bid_submitted':
        require(authz,obj,'edit_draft');date=data.get('result_date')
        if not date or not note.strip() or date>business_date() or date<obj.bid_submitted_at.astimezone(ZoneInfo('Asia/Kolkata')).date():
            raise DomainError('Record an actual result date and findings',code='INVALID_RESULT')
        freeze(obj,'result',data.get('proof_file'),user);obj.result_date=date;obj.result_note=note;obj.status=action
    elif action=='cancel' and obj.status in (*EDITABLE,'approved'):
        require(authz,obj,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason required')
        obj.status='cancelled'
    else:raise DomainError('Invalid tender transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj


def set_agreement(obj,data):
    for k,v in data.items():setattr(obj,k,v)
    obj.agreement_key=normal(obj.agreement_no)
    if not obj.agreement_key or not normal(obj.loa_no) or obj.contract_value<=0:raise DomainError('Valid LOA, agreement and positive contract value required')
    if not (obj.tender.result_date<=obj.loa_date<=obj.agreement_date<=business_date()) or obj.commencement_date<obj.loa_date or obj.completion_date<obj.commencement_date:
        raise DomainError('Check result, LOA, agreement, commencement and completion dates',code='INVALID_DATES')
    if obj.contract_value!=obj.tender.bid_value and not obj.variation_reason.strip():raise DomainError('Explain the contract value difference from the approved bid',code='CONTRACT_VALUE_VARIANCE')
    if ClientAgreement.objects.filter(entity_id=obj.entity_id,agreement_key=obj.agreement_key).exclude(pk=obj.pk).exists():raise DomainError('Agreement number already exists in this entity',code='DUPLICATE_AGREEMENT',status=409)


@transaction.atomic
def agreement_create(user,tender,version,authz,**data):
    Project.objects.select_for_update().get(pk=tender.project_id)
    LegalEntity.objects.select_for_update().get(pk=tender.entity_id)
    tender=Tender.objects.select_for_update().get(pk=tender.pk);check_version(tender,version)
    obj=ClientAgreement(org_id=tender.org_id,entity_id=tender.entity_id,project_id=tender.project_id,tender=tender,created_by=user,updated_by=user)
    require(authz,obj,'create_draft')
    if tender.status!='won':raise DomainError('Only a won tender may create a client agreement',code='TENDER_NOT_WON',status=409)
    if ClientAgreement.objects.filter(tender=tender).exists():raise DomainError('Continue the existing agreement case',code='AGREEMENT_EXISTS',status=409)
    set_agreement(obj,data);obj.document_no=next_document_no(tender.entity,'LOA');changed(obj,user,'create');changed(tender,user,'agreement_created');return obj


@transaction.atomic
def agreement_update(user,agreement,version,authz,**data):
    Project.objects.select_for_update().get(pk=agreement.project_id)
    LegalEntity.objects.select_for_update().get(pk=agreement.entity_id)
    Tender.objects.select_for_update().get(pk=agreement.tender_id)
    obj=ClientAgreement.objects.select_for_update().get(pk=agreement.pk);check_version(obj,version);require(authz,obj,'edit_draft')
    if obj.status not in EDITABLE:raise DomainError('Approved or in-review agreements cannot be edited',code='NOT_EDITABLE',status=409)
    set_agreement(obj,data);changed(obj,user,'update');return obj


@transaction.atomic
def agreement_transition(user,agreement,action,version,note,authz):
    Tender.objects.select_for_update().get(pk=agreement.tender_id)
    obj=ClientAgreement.objects.select_for_update().get(pk=agreement.pk);check_version(obj,version)
    if action=='submit' and obj.status in EDITABLE:
        require(authz,obj,'submit');set_agreement(obj,{})
        if not list(evidence(obj).filter(is_current=True).select_for_update()):raise DomainError('Attach signed LOA/agreement evidence',code='PROOF_REQUIRED')
        engine.submit(obj,user,amount=obj.contract_value);obj.status='in_review'
    elif action in ('approve','return','reject') and obj.status=='in_review':
        if action=='approve' and obj.contract_value!=obj.tender.bid_value and not note.strip():raise DomainError('Independent checker must explain the contract value variance',code='CONTRACT_VALUE_VARIANCE')
        outcome=engine.decide(obj,user,action,note,authz=authz)
        if outcome in ('approved','returned','rejected'):
            obj.status=outcome
            if outcome=='approved':obj.approved_at=timezone.now()
    else:raise DomainError('Invalid agreement transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note);return obj
