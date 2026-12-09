"""SN-01–03 atomic lifecycle, exact evidence, project-qualified assignment and notices."""
import hashlib,json
from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from core.models import Project,Site
from core.services import DomainError,Forbidden,audit,emit,bump,check_version,next_document_no,business_date
from iam.authz import Authz
from iam.models import User,RoleAssignment
from files.models import FileObject
from workflow import engine
from .models import Snag,SnagWaiver,SnagNotice,SEVERITIES,CATEGORIES

ACTIVE=['open','assigned','in_progress','ready_verification']

def need(authz,obj,action):
    if not authz.can(obj.RESOURCE,action,obj).allowed:raise Forbidden('Not permitted for this snag')

def lock_project(project):
    p=Project.objects.select_for_update().get(pk=project.pk)
    if p.status=='closed':raise DomainError('Project is closed',code='PROJECT_CLOSED',status=409)
    return p

def lock(snag):
    lock_project(snag.project)
    return Snag.objects.select_for_update().get(pk=snag.pk)

def who(user):return user.get_full_name() or user.username

def pick(user):
    """Option label for people pickers: name plus active role(s), so identical display names stay distinguishable."""
    from iam.models import RoleAssignment
    roles=sorted({a.role.name for a in RoleAssignment.objects.filter(RoleAssignment.active_q(),user=user).select_related('role')})
    return {'id':str(user.pk),'name':who(user),'label':f"{who(user)} · {', '.join(roles)}" if roles else f"{who(user)} · {user.username}"}

def change(o,user,action,note='',extra=None):
    o.save();bump(o,user)
    entry={'action':action,'at':timezone.now().isoformat(),'actorId':str(user.pk),'actor':who(user),'version':o.version,'note':note,**(extra or {})}
    o.history=[*o.history,entry];o.save(update_fields=['history'])
    audit('quality_snag.'+action,o,actor=user,reason=note,data=extra or {})
    emit('quality_snag.'+action,f'snag:{o.pk}:{o.version}:{action}',{'id':str(o.pk),'projectId':str(o.project_id)})
    return o

def eligible(user,snag,action='view'):
    return user.is_active and not user.party_id and user.org_id==snag.org_id and Authz(user).can('quality_snag',action,snag).allowed and (action!='verify' or any(g.role in ['PROJECT_MANAGER','QA_LEAD'] for g in Authz(user).grantables))

def staff(snag,action='view'):
    return [u for u in User.objects.filter(org_id=snag.org_id,is_active=True,party_id__isnull=True).order_by('first_name','username') if eligible(u,snag,action)]

def person(snag,pk,action='work'):
    u=User.objects.filter(pk=pk,org_id=snag.org_id,is_active=True,party_id__isnull=True).first()
    if not u or not eligible(u,snag,action):raise DomainError('Choose active staff assigned to this project',code='ASSIGNEE_OUT_OF_SCOPE',field_errors={'assigneeId':['Not eligible in this project']})
    return u

def photos(snag,ids,required=True):
    ids=[str(i) for i in ids]
    if not ids and required:raise DomainError('Upload and complete mandatory photo evidence; this draft is preserved',code='MISSING_EVIDENCE',field_errors={'photoIds':['Complete at least one photo upload']},status=409)
    if len(set(ids))!=len(ids):raise DomainError('A photo is selected more than once')
    fs=list(FileObject.objects.filter(pk__in=ids,org_id=snag.org_id,owner_type=snag._meta.label_lower,owner_id=snag.pk,status='complete',is_removed=False,is_current=True,content_type__startswith='image/').order_by('created_at','id'))
    if len(fs)!=len(ids):raise DomainError('A required photo is pending, rejected, removed or belongs to another record',code='MISSING_EVIDENCE',field_errors={'photoIds':['Wait for all selected uploads to complete']},status=409)
    return [{'fileId':str(f.pk),'filename':f.filename,'revision':f.revision,'checksum':f.checksum_sha256,'capturedAt':(f.created_at if getattr(snag,'status','') in ['in_progress','assigned'] else getattr(snag,'captured_at',f.created_at)).isoformat(),'location':getattr(snag,'location','Waiver authority evidence')} for f in fs]

def notice(snag,trigger,recipient,stage=1):
    if not eligible(recipient,snag):return False
    event=f'snag-notice:{snag.pk}:{snag.assignment_cycle}:{trigger}:{stage}:{recipient.pk}'
    n,new=SnagNotice.objects.get_or_create(source_event_id=event,defaults={'snag':snag,'trigger':trigger,'stage':stage,'cycle':snag.assignment_cycle,'recipient':recipient})
    if new:emit('quality_snag.notification',event,{'noticeId':str(n.pk),'snagId':str(snag.pk),'recipientId':str(recipient.pk),'trigger':trigger,'stage':stage,'deliveryState':'queued'})
    return new

def stakeholders(snag,trigger):
    ids={str(snag.created_by_id),*(str(i) for i in snag.watchers)}
    if snag.assignee_id:ids.add(str(snag.assignee_id))
    if snag.verifier_id:ids.add(str(snag.verifier_id))
    return sum(notice(snag,trigger,u) for u in User.objects.filter(pk__in=ids))

def validate_links(o):
    from projects.models import WbsNode
    from contracts.models import WorkOrder
    if o.site_id and not Site.objects.filter(pk=o.site_id,project_id=o.project_id,is_active=True).exists():raise DomainError('Site must be active in the selected project')
    if o.wbs_id and not WbsNode.objects.filter(pk=o.wbs_id,project_id=o.project_id,is_active=True).exists():raise DomainError('WBS must be active in the selected project')
    if o.wo_id and not WorkOrder.objects.filter(pk=o.wo_id,project_id=o.project_id,status__in=['released','closed']).exists():raise DomainError('Choose a released work order in this project')
    if o.wo_id and o.wbs_id and not o.wo.lines.filter(wbs_id=o.wbs_id).exists():raise DomainError('WBS does not belong to the selected work order')
    if o.category not in CATEGORIES or o.severity not in SEVERITIES:raise DomainError('Choose a valid category and severity')
    if o.severity=='critical' and not o.blocking:raise DomainError('Critical snags must block completion')
    if o.captured_at>timezone.now()+timedelta(minutes=5):raise DomainError('Photo capture time cannot be in the future')
    if not o.summary.strip() or not o.location.strip():raise DomainError('Summary and physical location are required')
    if o.latitude is not None and not -90<=o.latitude<=90:raise DomainError('Latitude must be between -90 and 90')
    if o.longitude is not None and not -180<=o.longitude<=180:raise DomainError('Longitude must be between -180 and 180')

@transaction.atomic
def create(user,authz,project,data):
    p=lock_project(project);data=dict(data)
    from django.core.serializers.json import DjangoJSONEncoder
    original={**{'site_id':None,'wbs_id':None,'wo_id':None,'description':'','latitude':None,'longitude':None},**data}
    original=json.loads(json.dumps(original,cls=DjangoJSONEncoder))
    existing=Snag.objects.filter(project=p,created_by=user,client_draft_id=data['client_draft_id']).first()
    if existing:
        need(authz,existing,'view')
        if existing.create_payload!=original:raise DomainError('Client draft ID already belongs to another payload',code='IDEMPOTENCY_CONFLICT',status=409)
        return existing
    o=Snag(org=p.org,entity=p.entity,project=p,created_by=user,updated_by=user,create_payload=original,**data)
    need(authz,o,'create_draft');validate_links(o);o.document_no=next_document_no(p.entity,o.DOC_TYPE);o.save()
    return change(o,user,'create')

@transaction.atomic
def update(user,authz,o,version,data):
    o=lock(o);check_version(o,version);need(authz,o,'edit_draft')
    if o.status!='draft' or o.created_by_id!=user.pk:raise DomainError('Only the creator can change an unsubmitted draft',code='NOT_EDITABLE',status=409)
    for k,v in data.items():setattr(o,k,v)
    validate_links(o);return change(o,user,'update')

@transaction.atomic
def assign(user,authz,o,version,assignee_id,verifier_id,due_at,watchers,note,stages=None):
    o=lock(o);check_version(o,version);need(authz,o,'assign')
    if o.status not in ['open','assigned','in_progress']:raise DomainError('Assign an open or active snag',code='INVALID_TRANSITION',status=409)
    if not note.strip():raise DomainError('Record the assignment / deadline reason',field_errors={'note':['Required']})
    if due_at<=timezone.now():raise DomainError('Choose a future action deadline')
    a=person(o,assignee_id);v=person(o,verifier_id,'verify')
    if a.pk==v.pk:raise DomainError('Assignee and verifier must be different people',code='SELF_VERIFICATION',status=409)
    if v.pk==o.created_by_id:raise DomainError('Choose a verifier independent of the snag raiser',code='SELF_VERIFICATION',status=409)
    watcher_ids=sorted({str(person(o,i,'view').pk) for i in watchers})
    before={'assigneeId':str(o.assignee_id) if o.assignee_id else None,'verifierId':str(o.verifier_id) if o.verifier_id else None,'dueAt':o.due_at.isoformat() if o.due_at else None}
    stages=stages if stages is not None else [{'afterHours':0,'roles':['PROJECT_MANAGER','QA_LEAD']}]
    for stage in stages:
        if stage['afterHours']<0 or not stage.get('roles') or any(r not in ['PROJECT_MANAGER','QA_LEAD','MANAGEMENT_VIEWER'] for r in stage['roles']):raise DomainError('Select non-negative escalation hours and permitted recipient roles')
    o.assignee=a;o.verifier=v;o.due_at=due_at;o.original_due_at=o.original_due_at or due_at;o.watchers=watcher_ids;o.escalation_stages=stages;o.assignment_cycle+=1;o.acknowledged_at=None;o.status='assigned'
    change(o,user,'assign',note,{'before':before,'assigneeId':str(a.pk),'assignee':who(a),'verifierId':str(v.pk),'verifier':who(v),'dueAt':due_at.isoformat(),'originalDueAt':o.original_due_at.isoformat()});stakeholders(o,'assignment');return o

@transaction.atomic
def transition(user,authz,o,version,action,note='',photo_ids=None,resolution_steps=''):
    o=lock(o);check_version(o,version);now=timezone.now()
    if action=='submit' and o.status=='draft':
        need(authz,o,'submit')
        if o.created_by_id!=user.pk:raise Forbidden('Only the draft creator can submit')
        o.initial_evidence=photos(o,photo_ids or []);o.submitted_at=now;o.status='open'
        change(o,user,'submit',note,{'evidence':o.initial_evidence});stakeholders(o,'submitted')
        if o.severity=='critical':
            for u in staff(o,'verify'):notice(o,'critical_failure',u)
        return o
    if action in ['acknowledge','start','progress','ready']:
        need(authz,o,'work')
        if o.assignee_id!=user.pk:raise Forbidden('Only the current assignee may update repair progress')
        if action=='acknowledge' and o.status=='assigned':o.acknowledged_at=now
        elif action=='start' and o.status=='assigned':
            if not o.acknowledged_at:raise DomainError('Acknowledge the assignment before starting work')
            o.status='in_progress'
        elif action=='progress' and o.status=='in_progress':
            if not note.strip():raise DomainError('Enter the progress note')
        elif action=='ready' and o.status=='in_progress':
            if not note.strip():raise DomainError('Explain the repair / resolution')
            o.fix_evidence=photos(o,photo_ids or []);o.resolution=note.strip();o.status='ready_verification';o.ready_at=now
            engine.submit(o,user)
        else:raise DomainError('This action is not available in the current state',code='INVALID_TRANSITION',status=409)
        change(o,user,action,note,{'evidence':o.fix_evidence} if action=='ready' else None);stakeholders(o,action);return o
    if action in ['verify','reopen']:
        need(authz,o,'verify')
        if o.verifier_id!=user.pk or user.pk in [o.assignee_id,o.created_by_id]:raise Forbidden('Only the named independent verifier may close or reopen this snag',code='SELF_VERIFICATION')
        if not note.strip():raise DomainError('Record the verification finding')
        if action=='verify' and o.status=='ready_verification':
            if not o.fix_evidence:raise DomainError('Repair photo evidence is required',code='MISSING_EVIDENCE',status=409)
            # Source checksum metadata remains immutable; selected exact revisions must still exist.
            _check_retained(o.fix_evidence)
            outcome=engine.decide(o,user,'approve',note,authz=authz)
            if outcome!='approved':raise DomainError('Verification route is not complete',code='ROUTE_PENDING',status=409)
            o.status='closed';o.closed_at=now;o.closed_by=user
        elif action=='reopen' and o.status in ['ready_verification','closed','waived']:
            if not resolution_steps.strip():raise DomainError('Record the required resolution steps',field_errors={'resolutionSteps':['Required']})
            if o.status=='ready_verification':engine.decide(o,user,'return',note,authz=authz)
            o.status='in_progress' if o.assignee_id else 'open';o.required_steps=resolution_steps.strip();o.closed_at=None;o.closed_by=None;o.assignment_cycle+=1
        else:raise DomainError('This verification is not available',code='INVALID_TRANSITION',status=409)
        change(o,user,action,note,{'requiredSteps':o.required_steps,'evidence':o.fix_evidence});stakeholders(o,action);return o
    raise DomainError('Action is not available in the current state',code='INVALID_TRANSITION',status=409)

def _check_retained(evidence):
    for f in evidence:
        if not FileObject.objects.filter(pk=f['fileId'],status='complete',is_removed=False,revision=f['revision'],checksum_sha256=f['checksum']).exists():raise DomainError('Retained evidence is no longer available; return and resubmit',code='EVIDENCE_CHANGED',status=409)

@transaction.atomic
def create_from_inspection(user,inspection,failed_items,authz=None):
    """One idempotent source ticket per failed stable item in an exact inspection revision."""
    authz=authz or Authz(user);lock_project(inspection.project);out=[]
    for item in failed_items:
        key=f'inspection:{inspection.pk}:r{inspection.revision}:item:{item.get("id",item.get("itemId"))}'
        old=Snag.objects.filter(source_key=key).first()
        if old:out.append(old);continue
        response=next((r for r in (inspection.snapshot or {}).get('responses',[]) if str(r.get('itemId'))==str(item.get('id',item.get('itemId')))),{})
        evidence=response.get('photos') or item.get('photos') or []
        o=Snag(org=inspection.org,entity=inspection.entity,project=inspection.project,site=inspection.site,wbs=inspection.wbs,wo=inspection.wo,created_by=user,updated_by=user,
               summary=item.get('question','Failed inspection item')[:300],description=f'Inspection {inspection.document_no} · revision {inspection.revision}',location=getattr(inspection,'location','Inspection location'),
               category='workmanship',severity=item.get('severity','major'),blocking=item.get('blockCompletion',True),captured_at=timezone.now(),status='open',submitted_at=timezone.now(),
               source_key=key,source_type=inspection._meta.label_lower,source_id=inspection.pk,source_snapshot={'documentNo':inspection.document_no,'revision':inspection.revision,'item':item,'response':response},initial_evidence=evidence)
        o.document_no=next_document_no(o.entity,o.DOC_TYPE);o.save();change(o,user,'inspection_failure','Generated from the exact failed inspection response',{'evidence':evidence});stakeholders(o,'submitted');out.append(o)
    return out

@transaction.atomic
def waiver_create(user,authz,snag,reason,risk_controls):
    o=lock(snag)
    if o.status not in ACTIVE:raise DomainError('Only an unresolved snag may be waived',code='INVALID_TRANSITION',status=409)
    if not reason.strip() or not risk_controls.strip():raise DomainError('Waiver reason and risk controls are required')
    if o.waivers.filter(status__in=['draft','in_review','returned']).exists():raise DomainError('A waiver is already open',code='OPEN_WAIVER',status=409)
    v=SnagWaiver(org=o.org,entity=o.entity,project=o.project,site=o.site,snag=o,reason=reason,risk_controls=risk_controls,created_by=user,updated_by=user,snag_version=o.version)
    need(authz,v,'create_draft');v.document_no=next_document_no(o.entity,v.DOC_TYPE);v.save();audit('quality_snag_waiver.create',v,actor=user);emit('quality_snag_waiver.created',f'quality-waiver:{v.pk}',{'id':str(v.pk)});return v

@transaction.atomic
def waiver_transition(user,authz,v,version,action,note=''):
    o=lock(v.snag);v=SnagWaiver.objects.select_for_update().get(pk=v.pk);check_version(v,version)
    if action=='submit' and v.status in ['draft','returned','rejected']:
        need(authz,v,'submit')
        if o.status not in ACTIVE:raise DomainError('The snag is already resolved',code='INVALID_TRANSITION',status=409)
        if v.created_by_id!=user.pk:raise Forbidden('Only the waiver creator may submit its evidence')
        proof=list(FileObject.objects.filter(org_id=v.org_id,owner_type=v._meta.label_lower,owner_id=v.pk,status='complete',is_removed=False,is_current=True).filter(Q(content_type__startswith='image/')|Q(content_type='application/pdf')).order_by('created_at','id'))
        if not proof:raise DomainError('Upload completed authority / risk acceptance evidence',code='MISSING_EVIDENCE',status=409)
        v.evidence=[{'fileId':str(f.pk),'filename':f.filename,'revision':f.revision,'checksum':f.checksum_sha256} for f in proof]
        v.snag_version=o.version;v.snag_snapshot={'status':o.status,'assigneeId':str(o.assignee_id) if o.assignee_id else None,'evidence':o.initial_evidence,'fixEvidence':o.fix_evidence}
        engine.submit(v,user);v.status='in_review'
    elif action in ['approve','return','reject'] and v.status=='in_review':
        if not note.strip():raise DomainError('Record the waiver decision and risk acceptance')
        if action=='approve':
            if user.pk in [o.created_by_id,o.assignee_id,v.created_by_id]:raise Forbidden('An independent authority must approve the waiver',code='SELF_APPROVAL')
            if o.version!=v.snag_version or o.status not in ACTIVE:raise DomainError('Snag changed during waiver review; return and resubmit',code='WAIVER_SOURCE_CHANGED',status=409)
            _check_retained(v.evidence)
        result=engine.decide(v,user,action,note,authz=authz)
        if result=='approved':
            v.status='approved';v.approved_by=user;v.approved_at=timezone.now();engine.cancel(o);o.status='waived';change(o,user,'waived',note,{'waiverId':str(v.pk),'waiverNo':v.document_no,'riskControls':v.risk_controls})
        elif result in ['returned','rejected']:v.status=result
    else:raise DomainError('Waiver action is not available',code='INVALID_TRANSITION',status=409)
    v.save();bump(v,user);audit('quality_snag_waiver.'+action,v,actor=user,reason=note);emit('quality_snag_waiver.'+action,f'quality-waiver:{v.pk}:{v.version}',{'id':str(v.pk)});return v

@transaction.atomic
def escalate(on=None):
    on=on or timezone.now();count=0
    for o in Snag.objects.filter(status__in=ACTIVE,due_at__lte=on).select_related('project'):
        lock_project(o.project);o=Snag.objects.select_for_update().get(pk=o.pk)
        for index,stage in enumerate(o.escalation_stages,1):
            if on<o.due_at+timedelta(hours=stage['afterHours']):continue
            for u in staff(o):
                if any(g.role in stage['roles'] and (g.all_projects or o.project_id in g.project_ids) for g in Authz(u).grantables):count+=notice(o,'overdue',u,index)
    return count

def evidence_locked(file_id):
    key=str(file_id)
    return Snag.objects.filter(Q(initial_evidence__contains=[{'fileId':key}])|Q(fix_evidence__contains=[{'fileId':key}])|Q(history__contains=[{'evidence':[{'fileId':key}]}])).exists() or SnagWaiver.objects.filter(evidence__contains=[{'fileId':key}]).exists()


def can_write_evidence(user,obj):
    if not Authz(user).can(obj.RESOURCE,'edit_draft',obj).allowed:return False
    if isinstance(obj,SnagWaiver):return obj.status in ['draft','returned','rejected'] and obj.created_by_id==user.pk
    return (obj.status=='draft' and obj.created_by_id==user.pk) or (obj.status in ['assigned','in_progress'] and obj.assignee_id==user.pk and Authz(user).can(obj.RESOURCE,'work',obj).allowed)
