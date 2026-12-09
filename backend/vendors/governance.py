"""Versioned vendor qualification, assessment and debarment services."""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from core.models import LegalEntity,Project
from core.services import DomainError,Forbidden,audit,bump,check_version,emit,next_document_no,business_date
from files.models import FileObject
from workflow import engine
from .models import (Vendor,VendorDocumentPolicy,VendorComplianceDocument,VendorDocumentAlert,VendorAssessmentTemplate,VendorAssessment,VendorDebarment,VendorDebarmentRevocation)
from .eligibility import DOCUMENT_TYPES
from .intelligence import kpis,q

EDITABLE=('draft','returned','rejected')
MODELS={'policies':VendorDocumentPolicy,'documents':VendorComplianceDocument,'templates':VendorAssessmentTemplate,'assessments':VendorAssessment,'debarments':VendorDebarment,'revocations':VendorDebarmentRevocation}
BASIS={'manual','on_time','quality','fulfilment'}


def require(authz,obj,action):
    if not authz.can(obj.RESOURCE,action,obj).allowed:raise Forbidden('Not permitted for this vendor operation')


def lock(entity,vendor=None,project=None):
    if project:
        p=Project.objects.select_for_update().get(pk=project.pk)
        if p.status=='closed':raise DomainError('Project is closed',code='PROJECT_CLOSED',status=409)
    LegalEntity.objects.select_for_update().get(pk=entity.pk)
    return Vendor.objects.select_for_update().get(pk=vendor.pk) if vendor else None


def changed(obj,user,action,note=''):
    if obj._state.adding:obj.save()
    else:
        obj.save();bump(obj,user)
    audit(f'{obj.RESOURCE}.{action}',obj,actor=user,reason=note)
    emit(f'{obj.RESOURCE}.{action}',f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}',{'id':str(obj.pk)})


def files(obj):return FileObject.objects.filter(org_id=obj.org_id,owner_type=obj._meta.label_lower,owner_id=obj.pk,status='complete',is_current=True,is_removed=False)


def template_validate(o):
    if not o.title.strip() or not o.criteria or not 1<=o.reassess_after_days<=3650:raise DomainError('Template title, criteria and reassessment interval are required')
    keys=set();total=Decimal(0)
    for c in o.criteria:
        key=c.get('key','').strip();weight=Decimal(str(c.get('weight',0)))
        if not key or key in keys or not c.get('label','').strip() or c.get('basis') not in BASIS or weight<=0 or weight>100:raise DomainError('Criteria need unique keys, labels, supported basis and positive weights')
        keys.add(key);total+=weight
    if total!=100:raise DomainError('Criterion weights must total exactly 100%',field_errors={'criteria':['Weights must total 100']})


def validate(kind,o):
    if kind=='policies':
        if not o.title.strip():raise DomainError('Name the compliance policy')
        seen=set()
        for rule in o.rules:
            typ=rule.get('documentType');types=rule.get('vendorTypes',[])
            if typ not in DOCUMENT_TYPES or typ in seen or not types or any(t not in Vendor.Type.values for t in types):raise DomainError('Choose unique document types and applicable vendor types')
            seen.add(typ)
    elif kind=='documents':
        if o.document_type not in DOCUMENT_TYPES or not o.reference.strip():raise DomainError('Certificate type and reference required')
        if o.expires_on and o.expires_on<o.valid_from:raise DomainError('Expiry cannot precede effective date')
        if o.vendor.entity_id!=o.entity_id:raise DomainError('Vendor entity mismatch')
        if o.supersedes_id:
            prior=VendorComplianceDocument.objects.get(pk=o.supersedes_id)
            if prior.vendor_id!=o.vendor_id or prior.document_type!=o.document_type or prior.status not in ['approved','superseded']:raise DomainError('Revision must replace the same vendor certificate type')
            if not o.revision_reason.strip():raise DomainError('Explain the renewed/revised certificate')
    elif kind=='templates':template_validate(o)
    elif kind=='assessments':
        if o.period_from>o.period_to or o.period_to>business_date():raise DomainError('Assessment needs an elapsed, valid period')
        if not o.project_id or o.project.entity_id!=o.entity_id or o.vendor.entity_id!=o.entity_id:raise DomainError('Assessment needs a project and vendor in the same entity')
        if o.template.status!='approved' or o.template.entity_id!=o.entity_id:raise DomainError('Select an approved scoring template of this entity')
    elif kind=='debarments':
        if o.starts_on>business_date() or o.ends_on and o.ends_on<o.starts_on:raise DomainError('Debarment start must be actual; expiry cannot precede it')
        if not o.authority.strip() or not o.reference.strip() or not o.reason.strip():raise DomainError('Record authority, order reference and reason')
        if VendorDebarment.objects.filter(entity_id=o.entity_id,reference__iexact=o.reference.strip(),authority__iexact=o.authority.strip()).exclude(pk=o.pk).exists():raise DomainError('Debarment order already recorded',code='DUPLICATE_DEBARMENT',status=409)
    elif kind=='revocations':
        if o.debarment.status!='approved' or o.debarment.revoked_at:raise DomainError('Only an active approved debarment may be revoked',code='INVALID_TRANSITION',status=409)
        if not o.reference.strip() or not o.reason.strip():raise DomainError('Record revocation authority and reason')
        if o.debarment.revocations.filter(status__in=['draft','returned','in_review']).exclude(pk=o.pk).exists():raise DomainError('Revocation request already open',code='OPEN_REVOCATION',status=409)


@transaction.atomic
def create(user,authz,kind,entity,data,project=None):
    data=dict(data);model=MODELS[kind];vendor=data.get('vendor') or (data['debarment'].vendor if kind=='revocations' else None)
    lock(entity,vendor,project)
    o=model(org_id=entity.org_id,entity=entity,project=project,created_by=user,updated_by=user,**data)
    require(authz,o,'create_draft')
    if vendor and vendor.org_id!=user.org_id:raise DomainError('Vendor belongs to another organisation')
    if kind=='documents':
        current=VendorComplianceDocument.objects.filter(vendor=vendor,document_type=o.document_type,status='approved').first()
        if current:
            if not o.supersedes_id or o.supersedes_id!=current.pk:raise DomainError('Use a new revision of the active certificate',code='USE_DOCUMENT_REVISION',status=409)
            o.revision=current.revision+1
        if VendorComplianceDocument.objects.filter(vendor=vendor,document_type=o.document_type,status__in=['draft','returned','in_review']).exists():raise DomainError('Finish the open certificate revision first',code='OPEN_DOCUMENT_REVISION',status=409)
    if kind=='templates' and o.supersedes_id:
        prior=VendorAssessmentTemplate.objects.get(pk=o.supersedes_id)
        if prior.entity_id!=entity.pk or prior.status!='approved':raise DomainError('Revise an approved template in this entity')
        o.revision=prior.revision+1
    if kind=='assessments':o.assessed_by=user
    validate(kind,o);o.document_no=next_document_no(entity,o.DOC_TYPE);changed(o,user,'create');return o


FIELDS={'policies':{'title','rules'},'documents':{'reference','valid_from','expires_on','revision_reason'},'templates':{'title','criteria','reassess_after_days'},'assessments':{'period_from','period_to','scores','comments'},'debarments':{'authority','reference','reason','starts_on','ends_on'},'revocations':{'reference','reason'}}
@transaction.atomic
def update(user,authz,kind,o,version,data):
    vendor=getattr(o,'vendor',None) or (o.debarment.vendor if kind=='revocations' else None);lock(o.entity,vendor,o.project)
    o=MODELS[kind].objects.select_for_update().get(pk=o.pk);check_version(o,version);require(authz,o,'edit_draft')
    if o.status not in EDITABLE:raise DomainError('Approved evidence/scores are frozen; create a new revision',code='NOT_EDITABLE',status=409)
    if set(data)-FIELDS[kind]:raise DomainError('Vendor, project, template and revision parent are fixed')
    for f,v in data.items():setattr(o,f,v)
    validate(kind,o);changed(o,user,'update');return o


def score_assessment(o,authz):
    validate('assessments',o)
    evidence=kpis(authz,o.vendor,o.project,o.period_from,o.period_to)
    criteria=o.template.criteria
    manual={r['key']:r for r in o.scores};scores=[];weighted=Decimal(0);available_weight=Decimal(0)
    metrics={'on_time':'onTimePct','quality':'rejectionPct','fulfilment':'fulfilmentPct'}
    for c in criteria:
        weight=Decimal(str(c['weight']));basis=c['basis'];value=None;note=''
        if basis=='manual':
            r=manual.get(c['key']);note=(r or {}).get('comment','').strip()
            if not r or not note:raise DomainError('Every qualitative criterion needs a score and evidence comment',field_errors={'scores':[c['label']]})
            value=Decimal(str(r.get('score',-1)))
            if not value.is_finite() or not 0<=value<=100:raise DomainError('Scores must be 0–100')
        else:
            sample=evidence['metrics'][metrics[basis]]
            if sample['value'] is not None:value=100-Decimal(sample['value']) if basis=='quality' else Decimal(sample['value'])
        if value is not None:weighted+=value*weight/100;available_weight+=weight
        scores.append({'key':c['key'],'label':c['label'],'basis':basis,'weight':q(weight),'score':q(value),'comment':note,'available':value is not None})
    # Do not inflate missing samples by re-normalising their weights; total unavailable until all required criteria exist.
    o.weighted_score=weighted.quantize(Decimal('.01')) if available_weight==100 else None
    o.template_snapshot={'id':str(o.template_id),'documentNo':o.template.document_no,'revision':o.template.revision,'title':o.template.title,'criteria':criteria,'reassessAfterDays':o.template.reassess_after_days}
    o.evidence_snapshot=evidence;o.scores=scores


@transaction.atomic
def transition(user,authz,kind,o,version,action,note=''):
    vendor=getattr(o,'vendor',None) or (o.debarment.vendor if kind=='revocations' else None);lock(o.entity,vendor,o.project)
    o=MODELS[kind].objects.select_for_update().get(pk=o.pk);check_version(o,version)
    if action=='submit' and o.status in EDITABLE:
        require(authz,o,'submit');validate(kind,o)
        if kind in ['documents','debarments','revocations']:
            evidence=list(files(o).select_for_update())
            if not evidence:raise DomainError('Attach the certificate / authority order',code='PROOF_REQUIRED',status=409)
            if kind=='documents':
                if len(evidence)!=1:raise DomainError('A certificate revision needs exactly one completed file',code='ONE_CERTIFICATE_FILE',status=409)
                f=evidence[0];o.file_snapshot={'id':str(f.pk),'filename':f.filename,'revision':f.revision,'checksum':f.checksum_sha256}
        if kind=='assessments':score_assessment(o,authz)
        engine.submit(o,user);o.status='in_review'
    elif action in ['approve','return','reject'] and o.status=='in_review':
        outcome=engine.decide(o,user,action,note,authz=authz)
        if outcome=='approved':
            if kind!='assessments':validate(kind,o)
            if kind=='documents':
                old=VendorComplianceDocument.objects.filter(vendor=o.vendor,document_type=o.document_type,status='approved').exclude(pk=o.pk).first()
                if old and o.supersedes_id!=old.pk:raise DomainError('Certificate authority changed; revise against the current document',code='STALE_DOCUMENT_REVISION',status=409)
                if old:old.status='superseded';changed(old,user,'superseded',o.document_no)
                o.approved_by=user
            if kind=='policies':
                for old in VendorDocumentPolicy.objects.filter(entity=o.entity,status='approved').exclude(pk=o.pk):old.status='superseded';changed(old,user,'superseded',o.document_no)
            if kind=='templates' and o.supersedes_id:
                old=VendorAssessmentTemplate.objects.select_for_update().get(pk=o.supersedes_id)
                if old.status!='approved':raise DomainError('Template parent no longer current',code='STALE_TEMPLATE',status=409)
                old.status='superseded';changed(old,user,'superseded',o.document_no)
            if kind=='assessments':o.reassessment_due=business_date()+timedelta(days=o.template_snapshot['reassessAfterDays'])
            if kind=='revocations':
                d=VendorDebarment.objects.select_for_update().get(pk=o.debarment_id);d.revoked_at=timezone.now();d.revocation_ref=o.reference;d.revocation_reason=o.reason;changed(d,user,'revoked',note)
            o.approved_at=timezone.now();o.status='approved'
        elif outcome in ['returned','rejected']:o.status=outcome
    elif action=='cancel' and o.status in EDITABLE:
        require(authz,o,'edit_draft')
        if not note.strip():raise DomainError('Cancellation reason is required')
        o.status='cancelled'
    else:raise DomainError('Invalid transition',code='INVALID_TRANSITION',status=409)
    changed(o,user,action,note);return o


@transaction.atomic
def generate_alerts(on=None):
    on=on or business_date();count=0
    for d in VendorComplianceDocument.objects.select_for_update().filter(status='approved',expires_on__isnull=False):
        remaining=(d.expires_on-on).days
        bucket=f'{remaining}_days' if remaining in [90,60,30,7,0] else f'overdue:{on}' if remaining<0 else None
        if not bucket:continue
        key=f'vendor-document:{d.pk}:{d.revision}:{bucket}'
        alert,made=VendorDocumentAlert.objects.get_or_create(source_key=key,defaults={'document':d,'on':on,'bucket':bucket,'snapshot':{'documentNo':d.document_no,'vendorId':str(d.vendor_id),'type':d.document_type,'expiresOn':str(d.expires_on),'daysRemaining':remaining,'file':d.file_snapshot}})
        if made:emit('vendor_document.expiry_alert',key,{'id':str(alert.pk),'documentId':str(d.pk),'vendorId':str(d.vendor_id)});count+=1
    return count
