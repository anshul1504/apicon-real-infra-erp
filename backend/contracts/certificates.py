"""WK-04 completion scope, independent snag resolution and workflow-approved waivers."""
from django.db import transaction
from django.utils import timezone
from core.services import DomainError,audit,emit,check_version,next_document_no,business_date
from .common import open_project,need,stamp,decide
from .models import WorkOrder,WorkOrderSnag,SnagWaiver,CompletionCertificate
from . import work_orders as wo_service


def lock(wo):
    open_project(wo.project)
    return WorkOrder.objects.select_for_update().get(pk=wo.pk)


@transaction.atomic
def raise_snag(user,authz,wo,data):
    wo=lock(wo)
    if wo.status!='released':raise DomainError('Snags require a released work order',code='INVALID_TRANSITION',status=409)
    if data.get('lineId') and not wo.lines.filter(pk=data['lineId']).exists():raise DomainError('Choose a line of this work order')
    s=wo_service.snag_raise(user,authz,wo,data)
    emit('wo_snag.raised',f'snag:{s.pk}',{'workOrderId':str(wo.pk),'id':str(s.pk)})
    return s


@transaction.atomic
def close_snag(user,authz,s,version,note):
    lock(s.wo);s=WorkOrderSnag.objects.select_for_update().get(pk=s.pk);check_version(s,version)
    if s.raised_by_id==user.pk:
        from .common import deny
        deny('An independent checker must close this snag')
    s=wo_service.snag_resolve(user,authz,s,'close',note)
    s.version+=1;s.save(update_fields=['version']);emit('wo_snag.closed',f'snag:{s.pk}:{s.version}',{'id':str(s.pk)})
    return s


@transaction.atomic
def waiver_create(user,authz,s,reason):
    wo=lock(s.wo);s=WorkOrderSnag.objects.select_for_update().get(pk=s.pk)
    if wo.status!='released' or s.status!='open':raise DomainError('Only an open snag on released work may be waived',code='INVALID_TRANSITION',status=409)
    if not reason.strip():raise DomainError('Explain the waiver basis')
    if s.waivers.filter(status__in=['draft','returned','in_review']).exists():raise DomainError('A waiver is already open',code='OPEN_WAIVER',status=409)
    v=SnagWaiver(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,snag=s,reason=reason.strip(),created_by=user,updated_by=user)
    need(authz,v,'create_draft');v.document_no=next_document_no(wo.entity,'WSW');v.save()
    audit('wo_snag_waiver.create',v,actor=user);emit('wo_snag_waiver.created',f'waiver:{v.pk}',{'id':str(v.pk)})
    return v


@transaction.atomic
def waiver_transition(user,authz,v,version,action,note=''):
    if action=='approve' and not note.strip():raise DomainError('Record the waiver approval / override note',field_errors={'note':['Required']})
    wo=lock(v.wo);v=SnagWaiver.objects.select_for_update().get(pk=v.pk);check_version(v,version)
    snag=WorkOrderSnag.objects.select_for_update().get(pk=v.snag_id)
    def check(o):
        if wo.status!='released' or snag.status!='open':raise DomainError('The snag is no longer open',code='INVALID_TRANSITION',status=409)
    def approve(o):
        check(o)
        if snag.raised_by_id==user.pk:
            from .common import deny
            deny('The snag raiser cannot approve its waiver')
        snag.status='waived';snag.resolution=f'{o.document_no}: {o.reason}'[:1000];snag.resolved_by=user;snag.resolved_at=timezone.now();snag.version+=1;snag.save();o.approved_at=timezone.now()
    decide(user,authz,v,action,note,on_submit=check,on_approve=approve)
    return v


def check_certificate(c):
    if c.wo.status!='released':raise DomainError('Certify only an open released work order',code='INVALID_TRANSITION',status=409)
    from core.quality_gates import require_completion
    require_completion(c.project, wo=c.wo)
    wo_service._check_cert(c)
    if not c.wo.start_date<=c.certified_on<=business_date():raise DomainError('Certificate date must be within elapsed work period')
    if not c.checklist:raise DomainError('Complete the certification checklist',code='CHECKLIST_REQUIRED',status=409)
    if any(not r.get('item','').strip() or not r.get('passed') or not r.get('evidenceRef','').strip() for r in c.checklist):
        raise DomainError('Every certification check needs a passed result and evidence / inspection reference',code='CHECKLIST_INCOMPLETE',status=409)


@transaction.atomic
def create(user,authz,wo,kind,on,remarks,checklist):
    wo=lock(wo)
    if not wo.start_date<=on<=business_date():raise DomainError('Certificate date must be within the elapsed work period')
    c=wo_service.cert_create(user,authz,wo,kind,on,remarks);c.checklist=checklist;c.save(update_fields=['checklist']);emit('completion_certificate.created',f'wcc:{c.pk}',{'id':str(c.pk)});return c


@transaction.atomic
def update(user,authz,c,version,remarks,checklist):
    lock(c.wo);c=CompletionCertificate.objects.select_for_update().get(pk=c.pk);check_version(c,version);need(authz,c,'edit_draft')
    if c.status not in ['draft','returned','rejected']:raise DomainError('Signed certification is frozen',code='NOT_EDITABLE',status=409)
    c.remarks=remarks;c.checklist=checklist;stamp(c,user,'update');return c


@transaction.atomic
def transition(user,authz,c,version,action,note=''):
    lock(c.wo);c=CompletionCertificate.objects.select_for_update().get(pk=c.pk);check_version(c,version)
    def evidence(o):
        from core.quality_gates import evidence_snapshot
        return wo_service._evidence(o.wo,o)+[{'type':'checklist',**r} for r in o.checklist]+[{'type':'work_order','id':str(o.wo_id),'revision':o.wo.revision}]+evidence_snapshot(o.project,wo=o.wo)
    def submit(o):
        check_certificate(o);o.evidence=evidence(o)
    def approve(o):
        original_scope,original_snags=o.scope,o.snags
        check_certificate(o)
        if o.evidence!=evidence(o) or original_scope!=o.scope or original_snags!=o.snags:
            raise DomainError('Certification sources changed during review; return and resubmit the current scope/evidence',code='CERT_SOURCES_CHANGED',status=409)
        o.signed_at=timezone.now();o.signed_by=user
    decide(user,authz,c,action,note,on_submit=submit,on_approve=approve,amount=sum((m.amount for m in c.wo.measurements.filter(status='approved')),0))
    return c


@transaction.atomic
def waiver_update(user,authz,v,version,reason):
    lock(v.wo);v=SnagWaiver.objects.select_for_update().get(pk=v.pk);check_version(v,version);need(authz,v,'edit_draft')
    if v.status not in ['draft','returned','rejected']:raise DomainError('Submitted waiver basis is frozen',code='NOT_EDITABLE',status=409)
    if not reason.strip():raise DomainError('State the waiver basis')
    v.reason=reason.strip();stamp(v,user,'update');return v
