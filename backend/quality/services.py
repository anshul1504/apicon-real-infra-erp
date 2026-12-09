"""Atomic inspection lifecycle. Submitted response revisions never change their questions or evidence."""
import copy,re,json
from datetime import timedelta
from decimal import Decimal,InvalidOperation
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from core.models import Project
from core.services import DomainError,Forbidden,audit,bump,check_version,emit,next_document_no,business_date
from files.models import FileObject
from iam.authz import Authz
from iam.models import User
from workflow import engine
from .models import ChecklistTemplate,Inspection,InspectionRevision,InspectionWaiver,EscalationNotice

EDITABLE=('draft','returned','rejected')

def need(authz,obj,action):
    if not authz.can(obj.RESOURCE,action,obj).allowed:raise Forbidden('Not permitted for this quality operation')

def project_lock(project):
    p=Project.objects.select_for_update().get(pk=project.pk)
    if p.status=='closed':raise DomainError('Project is closed',code='PROJECT_CLOSED',status=409)
    return p

def changed(obj,user,action,note=''):
    obj.save();bump(obj,user)
    audit(f'{obj.RESOURCE}.{action}',obj,actor=user,reason=note)
    emit(f'{obj.RESOURCE}.{action}',f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}',{'id':str(obj.pk)})

def create_stamp(obj,user):
    obj.document_no=next_document_no(obj.entity,obj.DOC_TYPE);obj.save()
    audit(f'{obj.RESOURCE}.create',obj,actor=user)
    emit(f'{obj.RESOURCE}.created',f'{obj.RESOURCE}:{obj.pk}:created',{'id':str(obj.pk)})

def eligible(user_id,project):
    u=User.objects.filter(pk=user_id,org=project.org,is_active=True,party_id__isnull=True).first()
    return u if u and Authz(u).check('qc_inspection','view',entity_id=project.entity_id,project_id=project.pk).allowed else None

def validate_template(t):
    if not t.items:raise DomainError('Add at least one inspection check')
    keys=set()
    for item in t.items:
        k=item.get('id','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',k) or k in keys:raise DomainError('Checklist item keys must be unique stable identifiers')
        keys.add(k)
        if not item.get('question','').strip():raise DomainError('Every checklist item needs a question')
        if item.get('minimum') is not None and item.get('maximum') is not None and Decimal(item['minimum'])>Decimal(item['maximum']):raise DomainError('Minimum cannot exceed maximum')
    for s in t.escalation_stages:
        if not eligible(s.get('recipientId'),t.project):raise DomainError('Escalation recipient must belong to this project',code='INVALID_RECIPIENT')
        if s.get('alternateId') and not eligible(s['alternateId'],t.project):raise DomainError('Alternate recipient must belong to this project',code='INVALID_RECIPIENT')

def template_snapshot(t):
    return {'id':str(t.pk),'documentNo':t.document_no,'title':t.title,'revision':t.revision,'items':copy.deepcopy(t.items),'escalationStages':copy.deepcopy(t.escalation_stages)}

@transaction.atomic
def template_create(user,authz,project,data,prior=None):
    p=project_lock(project)
    if prior:
        prior=ChecklistTemplate.objects.select_for_update().get(pk=prior.pk);need(authz,prior,'edit_draft')
        if prior.status!='approved':raise DomainError('Revise an approved template',code='INVALID_TRANSITION',status=409)
        if ChecklistTemplate.objects.filter(supersedes=prior,status__in=['draft','returned','in_review']).exists():raise DomainError('A template revision is already open',status=409)
    t=ChecklistTemplate(org=p.org,entity=p.entity,project=p,created_by=user,updated_by=user,supersedes=prior,revision=prior.revision+1 if prior else 0,**data)
    need(authz,t,'create_draft');validate_template(t);create_stamp(t,user);return t

@transaction.atomic
def template_update(user,authz,t,version,data):
    project_lock(t.project);t=ChecklistTemplate.objects.select_for_update().get(pk=t.pk);check_version(t,version);need(authz,t,'edit_draft')
    if t.status not in EDITABLE:raise DomainError('Approved templates require a new revision',code='NOT_EDITABLE',status=409)
    for k,v in data.items():setattr(t,k,v)
    validate_template(t);changed(t,user,'update');return t


def _links(i):
    from core.models import Site
    from projects.models import WbsNode
    from contracts.models import WorkOrder
    if i.site_id and not Site.objects.filter(pk=i.site_id,project_id=i.project_id).exists():raise DomainError('Select a site in this project')
    if i.wbs_id and not WbsNode.objects.filter(pk=i.wbs_id,project_id=i.project_id,is_active=True).exists():raise DomainError('Select an active WBS in this project')
    if i.wo_id:
        if not WorkOrder.objects.filter(pk=i.wo_id,project_id=i.project_id,status='released').exists():raise DomainError('Select a released work order in this project')
        if i.wbs_id and not i.wo.lines.filter(wbs_id=i.wbs_id).exists():raise DomainError('WBS is outside the selected work order')
    if i.activity_key:
        from projects.models import Activity
        if not Activity.objects.filter(schedule__project=i.project,key=i.activity_key).exists():raise DomainError('Choose an activity from this project')

@transaction.atomic
def inspection_create(user,authz,project,template,data):
    p=project_lock(project);template=ChecklistTemplate.objects.select_for_update().get(pk=template.pk)
    if template.project_id!=p.pk or template.status!='approved':raise DomainError('Select an approved project checklist template')
    canonical=json.loads(json.dumps({'templateId':str(template.pk),**data},default=str,sort_keys=True))
    i=Inspection(org=p.org,entity=p.entity,project=p,template=template,template_snapshot=template_snapshot(template),created_by=user,updated_by=user,**data)
    need(authz,i,'create_draft');_links(i)
    if i.inspected_on>business_date():raise DomainError('Inspection date cannot be in the future')
    existing=Inspection.objects.filter(org=p.org,created_by=user,client_draft_id=i.client_draft_id).first()
    if existing:
        if existing.create_payload==canonical:return existing
        raise DomainError('This client draft already exists with different content',code='CLIENT_DRAFT_EXISTS',field_errors={'clientDraftId':[str(existing.pk)]},status=409)
    i.create_payload=canonical
    create_stamp(i,user);return i

@transaction.atomic
def inspection_update(user,authz,i,version,data):
    project_lock(i.project);i=Inspection.objects.select_for_update().get(pk=i.pk);check_version(i,version);need(authz,i,'edit_draft')
    if i.status not in EDITABLE:raise DomainError('Submitted responses are frozen; return or revise first',code='NOT_EDITABLE',status=409)
    if i.revisions.filter(revision=i.revision).exists():i.revision+=1;i.status='draft'
    for k,v in data.items():setattr(i,k,v)
    _links(i)
    if i.inspected_on>business_date():raise DomainError('Inspection date cannot be in the future')
    changed(i,user,'update');return i


def evaluate(i):
    rows={r['itemId']:copy.deepcopy(r) for r in i.responses};items=i.template_snapshot['items'];valid={x['id'] for x in items}
    if len(rows)!=len(i.responses) or set(rows)-valid:raise DomainError('Responses must reference distinct items in this frozen checklist')
    result=[];failed=[]
    for item in items:
        r=rows.get(item['id'])
        if not r:raise DomainError('Answer every checklist item',code='CHECKLIST_INCOMPLETE',field_errors={item['id']:['Response required']})
        if r['outcome']=='na' and item.get('mandatory',True):raise DomainError('Mandatory items cannot be marked not applicable')
        if r['outcome'] in ['fail','na'] and not r.get('remark','').strip():raise DomainError('Explain failed / not applicable checks')
        if item.get('minimum') is not None or item.get('maximum') is not None:
            try:value=Decimal(str(r.get('value','')))
            except InvalidOperation:raise DomainError('Enter the measured numeric value',field_errors={item['id']:['Numeric result required']})
            if not value.is_finite():raise DomainError('Numeric result must be finite')
            in_range=(item.get('minimum') is None or value>=Decimal(item['minimum'])) and (item.get('maximum') is None or value<=Decimal(item['maximum']))
            if r['outcome']!=('pass' if in_range else 'fail'):raise DomainError('Outcome must agree with the configured numeric threshold')
        photos=[]
        for photo in r.get('photos',[]):
            f=FileObject.objects.filter(pk=photo['fileId'],owner_type='quality.inspection',owner_id=i.pk,org=i.org,status='complete',is_removed=False,scan_status='clean').first()
            if not f or not f.content_type.startswith('image/'):raise DomainError('A response photo is missing, pending or invalid; the draft remains available',code='PHOTO_REQUIRED',field_errors={item['id']:['Complete a valid photo upload']})
            captured=photo['capturedAt']
            if isinstance(captured,str):captured=parse_datetime(captured)
            if not captured:raise DomainError('Photo capture timestamp is invalid')
            if timezone.is_naive(captured):raise DomainError('Photo capture time needs a timezone')
            if captured>timezone.now()+timedelta(minutes=5):raise DomainError('Photo capture time cannot be in the future')
            photos.append({'fileId':str(f.pk),'revision':f.revision,'checksum':f.checksum_sha256,'filename':f.filename,'capturedAt':captured.isoformat(),'location':photo.get('location','')})
        required=item.get('photoRequired',False) or (r['outcome']=='fail' and item.get('severity')=='critical')
        if required and not photos:raise DomainError('Upload mandatory response evidence; the draft is preserved',code='PHOTO_REQUIRED',field_errors={item['id']:['Photo required']})
        row={**copy.deepcopy(item),**r,'photos':photos};row['itemId']=item['id'];result.append(row)
        if r['outcome']=='fail':failed.append(row)
    return {'template':copy.deepcopy(i.template_snapshot),'responses':result,'location':i.location,'inspectedOn':str(i.inspected_on),'remarks':i.remarks,'revision':i.revision},failed

@transaction.atomic
def transition(user,authz,obj,version,action,note=''):
    project_lock(obj.project);obj=type(obj).objects.select_for_update().get(pk=obj.pk);check_version(obj,version)
    if action=='revise' and isinstance(obj,Inspection):
        need(authz,obj,'edit_draft')
        if obj.status!='approved' or not note.strip():raise DomainError('Reinspect an approved inspection with a reason',status=409)
        obj.revision+=1;obj.status='draft';obj.reviewed_at=None;obj.reviewed_by=None;obj.passed=None;changed(obj,user,'revise',note);return obj
    if action=='submit' and obj.status in EDITABLE:
        need(authz,obj,'submit')
        if isinstance(obj,ChecklistTemplate):validate_template(obj)
        elif isinstance(obj,Inspection):
            if obj.revisions.filter(revision=obj.revision).exists():obj.revision+=1
            snapshot,failed=evaluate(obj);obj.snapshot=snapshot;obj.passed=not bool(failed);obj.blocking=obj.blocking or any(r.get('mandatory',True) and r.get('blockCompletion',True) for r in failed)
            obj.submitted_at=timezone.now();obj.reviewed_at=None;obj.reviewed_by=None
            InspectionRevision.objects.create(inspection=obj,revision=obj.revision,snapshot=snapshot,submitted_at=obj.submitted_at,submitted_by=user)
            raised=[r for r in failed if r.get('raiseSnag',False)]
            if raised:
                from snags.services import create_from_inspection
                create_from_inspection(user,obj,raised,authz=authz)
        elif isinstance(obj,InspectionWaiver):
            if not obj.inspection.blocking or obj.inspection.revision!=obj.inspection_revision:raise DomainError('Only the current blocking inspection revision may be waived',status=409)
            if not FileObject.objects.filter(owner_type='quality.inspectionwaiver',owner_id=obj.pk,status='complete',is_removed=False).exists():raise DomainError('Attach waiver authority evidence',code='PROOF_REQUIRED',status=409)
        engine.submit(obj,user);obj.status='in_review'
    elif action in ['approve','return','reject'] and obj.status=='in_review':
        if action in ['return','reject'] and not note.strip():raise DomainError('Record the review reason')
        if isinstance(obj,InspectionWaiver) and action=='approve':
            if obj.inspection.created_by_id==user.pk:raise Forbidden('The inspector cannot approve a waiver of their own failure')
            if not note.strip():raise DomainError('Record the waiver approval basis')
        decision=engine.decide(obj,user,action,note,authz=authz)
        if decision in ['approved','returned','rejected']:
            obj.status=decision
            if isinstance(obj,Inspection):
                rev=obj.revisions.get(revision=obj.revision);rev.reviewed_at=timezone.now();rev.reviewed_by=user;rev.decision=decision;rev.review_note=note;rev.save(update_fields=['reviewed_at','reviewed_by','decision','review_note'])
                obj.reviewed_at=rev.reviewed_at;obj.reviewed_by=user
                if decision=='approved':obj.blocking=any(r.get('outcome')=='fail' and r.get('mandatory',True) and r.get('blockCompletion',True) for r in obj.snapshot['responses'])
            elif decision=='approved':
                obj.approved_at=timezone.now()
                if isinstance(obj,ChecklistTemplate) and obj.supersedes_id:
                    prior=ChecklistTemplate.objects.select_for_update().get(pk=obj.supersedes_id);prior.status='superseded';changed(prior,user,'supersede')
                if isinstance(obj,InspectionWaiver):
                    obj.approved_by=user
                    target=Inspection.objects.select_for_update().get(pk=obj.inspection_id)
                    if target.revision!=obj.inspection_revision or not target.blocking:raise DomainError('Inspection changed; submit a current waiver',code='STALE_WAIVER',status=409)
    elif action=='cancel' and obj.status in EDITABLE:
        need(authz,obj,'edit_draft')
        if isinstance(obj,Inspection) and obj.blocking:raise DomainError('Resolve or waive a blocking failed inspection before cancellation',status=409)
        if not note.strip():raise DomainError('Record cancellation reason')
        obj.status='cancelled'
    else:raise DomainError('Invalid quality transition',code='INVALID_TRANSITION',status=409)
    changed(obj,user,action,note)
    if isinstance(obj,Inspection) and action=='submit':generate_escalations(inspection=obj)
    return obj

@transaction.atomic
def waiver_create(user,authz,i,reason):
    p=project_lock(i.project);i=Inspection.objects.select_for_update().get(pk=i.pk)
    if not i.blocking or i.snapshot.get('revision')!=i.revision:raise DomainError('Only a submitted blocking failed inspection revision can be waived')
    if i.waivers.filter(inspection_revision=i.revision,status__in=['draft','in_review','returned']).exists():raise DomainError('A waiver is already open',status=409)
    w=InspectionWaiver(org=p.org,entity=p.entity,project=p,inspection=i,inspection_revision=i.revision,reason=reason,created_by=user,updated_by=user)
    need(authz,w,'create_draft');create_stamp(w,user);return w

@transaction.atomic
def generate_escalations(now=None,inspection=None):
    now=now or timezone.now();count=0
    qs=Inspection.objects.filter(submitted_at__isnull=False).exclude(status='cancelled')
    if inspection:qs=qs.filter(pk=inspection.pk)
    for pk,project_id in qs.order_by('project_id','pk').values_list('pk','project_id'):
        p=Project.objects.select_for_update().get(pk=project_id)
        if p.status=='closed':continue
        i=Inspection.objects.select_for_update(of=('self',)).select_related('project','created_by','entity').get(pk=pk)
        failed=[r for r in i.snapshot.get('responses',[]) if r.get('outcome')=='fail']
        if not failed:continue
        source_revision=i.snapshot.get('revision',i.revision)
        if i.waivers.filter(inspection_revision=source_revision,status='approved').exists():continue
        for stage,s in enumerate(i.template_snapshot.get('escalationStages',[]),1):
            trigger=s.get('trigger','overdue');hours=s.get('afterHours',24)
            if trigger=='critical' and not any(r.get('severity')=='critical' for r in failed):continue
            if now<i.submitted_at+timedelta(hours=hours):continue
            recipient=eligible(s.get('recipientId'),i.project) or eligible(s.get('alternateId'),i.project)
            if not recipient:continue
            key=f'qc:{i.pk}:{source_revision}:{trigger}:{stage}'
            if EscalationNotice.objects.filter(source_event_id=key).exists():continue
            n=EscalationNotice(org=i.org,entity=i.entity,project=i.project,inspection=i,inspection_revision=source_revision,trigger=trigger,stage=stage,recipient=recipient,
                 recipient_snapshot={'id':str(recipient.pk),'name':recipient.get_full_name() or recipient.username,'usedAlternate':str(recipient.pk)!=str(s.get('recipientId'))},queued_at=now,source_event_id=key,status='open',created_by=i.created_by,updated_by=i.created_by)
            n.document_no=next_document_no(i.entity,'QCE');n.save();audit('qc_escalation.queued',n,actor=i.created_by)
            emit('qc_escalation.queued',key,{'id':str(n.pk),'recipientId':str(recipient.pk),'deliveryState':'queued_internal'});count+=1
    return count


def evidence_locked(file_id):
    return InspectionRevision.objects.filter(snapshot__responses__contains=[{'photos':[{'fileId':str(file_id)}]}]).exists()
