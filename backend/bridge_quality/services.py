"""Atomic bridge QA: approved criteria, retained sign-offs, laboratory holds and independent NCR disposition."""
from datetime import timedelta
from decimal import Decimal,InvalidOperation
from django.db import transaction
from django.utils import timezone
from core.models import Project
from core.services import DomainError,Forbidden,audit,emit,bump,check_version,next_document_no,business_date
from files.models import FileObject
from workflow import engine
from contracts.common import decide,EDITABLE
from .models import TestPlan,QualityRecord,KINDS,PLAN_KINDS


def need(authz,obj,action):
    if not authz.can(obj.RESOURCE,action,obj).allowed:raise Forbidden('Not permitted for this bridge QA operation')


def lock(project):
    p=Project.objects.select_for_update().get(pk=project.pk)
    if p.status=='closed':raise DomainError('Project is closed',code='PROJECT_CLOSED',status=409)
    return p


def changed(o,user,action,note=''):
    new=o._state.adding;o.save()
    if not new:bump(o,user)
    audit(f'{o.RESOURCE}.{action}',o,actor=user,reason=note)
    emit(f'{o.RESOURCE}.{action}',f'{o.RESOURCE}:{o.pk}:{o.version}:{action}',{'id':str(o.pk),'kind':o.kind})


def num(v,label,positive=False):
    try:n=Decimal(str(v))
    except (InvalidOperation,TypeError,ValueError):raise DomainError(f'{label} must be a number')
    if not n.is_finite() or positive and n<=0:raise DomainError(f'{label} must be a finite positive number')
    return n


def validate_plan(p):
    if p.kind not in PLAN_KINDS or not p.title.strip() or not p.specification.strip() or not p.criteria:raise DomainError('Name the test plan, specification and engineering criteria')
    keys=set()
    for c in p.criteria:
        key=c.get('key','');phase=c.get('phase',p.kind)
        if not key or (phase,key) in keys or not c.get('label') or c.get('type') not in ['number','check']:raise DomainError('Criteria require unique phase/key, wording and number/check type')
        if phase not in (['pour','cube'] if p.kind=='concrete' else [p.kind]):raise DomainError('Criterion phase does not match this test plan')
        keys.add((phase,key))
        if c['type']=='number':
            if c.get('minimum') is None and c.get('maximum') is None:raise DomainError('Numeric engineering criteria require an explicit acceptance limit')
            lo=num(c['minimum'],'Minimum') if c.get('minimum') is not None else None;hi=num(c['maximum'],'Maximum') if c.get('maximum') is not None else None
            if lo is not None and hi is not None and lo>hi:raise DomainError('Minimum cannot exceed maximum')
    if p.kind=='concrete':
        ages=p.configuration.get('cubeAges',[]);count=p.configuration.get('samplesPerAge')
        if not ages or any(not isinstance(a,int) or isinstance(a,bool) or a<=0 or a>365 for a in ages) or len(ages)!=len(set(ages)):raise DomainError('Specify unique cube-test ages in elapsed days')
        if not isinstance(count,int) or isinstance(count,bool) or not 1<=count<=100:raise DomainError('Specify required samples per age')
        if not any(c.get('phase')=='cube' for c in p.criteria):raise DomainError('Concrete test plan requires cube strength criteria')


@transaction.atomic
def plan_create(user,authz,project,data):
    p=lock(project);data=dict(data);prior=data.pop('supersedes',None)
    o=TestPlan(org=p.org,entity=p.entity,project=p,created_by=user,updated_by=user,**data);need(authz,o,'create_draft')
    if prior:
        prior=TestPlan.objects.select_for_update().get(pk=prior.pk)
        if prior.project_id!=p.pk or prior.kind!=o.kind or prior.status!='approved' or not o.revision_reason.strip():raise DomainError('Revise an approved same-project plan with a reason')
        if TestPlan.objects.filter(supersedes=prior,status__in=['draft','returned','in_review','approved']).exists():raise DomainError('A later plan revision already exists',status=409)
        o.supersedes=prior;o.revision=prior.revision+1
    validate_plan(o);o.document_no=next_document_no(p.entity,o.DOC_TYPE);changed(o,user,'create');return o


@transaction.atomic
def plan_update(user,authz,o,version,data):
    lock(o.project);o=TestPlan.objects.select_for_update().get(pk=o.pk);check_version(o,version);need(authz,o,'edit_draft')
    if o.status not in EDITABLE:raise DomainError('Approved plan is frozen; create a revision',code='NOT_EDITABLE',status=409)
    for k,v in data.items():setattr(o,k,v)
    validate_plan(o);changed(o,user,'update');return o


@transaction.atomic
def plan_transition(user,authz,o,version,action,note=''):
    lock(o.project);o=TestPlan.objects.select_for_update().get(pk=o.pk);check_version(o,version)
    def approve(p):
        p.signed_at=timezone.now();p.signed_by=user
        if p.supersedes_id:
            prior=TestPlan.objects.select_for_update().get(pk=p.supersedes_id)
            if prior.status!='approved':raise DomainError('Predecessor plan is no longer current; return and review',code='SOURCE_CHANGED',status=409)
            prior.status='superseded';changed(prior,user,'supersede',p.revision_reason)
    decide(user,authz,o,action,note,on_submit=validate_plan,on_approve=approve);return o


def file_snapshot(o):
    return [{'fileId':str(f.pk),'filename':f.filename,'revision':f.revision,'checksum':f.checksum_sha256} for f in FileObject.objects.filter(org=o.org,owner_type=o._meta.label_lower,owner_id=o.pk,status='complete',is_current=True,is_removed=False).order_by('pk')]


def plan_snapshot(p):
    return {'id':str(p.pk),'documentNo':p.document_no,'revision':p.revision,'kind':p.kind,'specification':p.specification,'criteria':p.criteria,'configuration':p.configuration,'signedBy':str(p.signed_by_id),'signedAt':p.signed_at.isoformat() if p.signed_at else None}


def validate_links(o):
    for name in ['wbs','wo','element','drawing','stage','plan','source']:
        obj=getattr(o,name)
        if obj and obj.project_id!=o.project_id:raise DomainError(f'{name} must belong to the same project',code='SOURCE_SCOPE',status=404)
    if o.site and o.site.project_id!=o.project_id:raise DomainError('Site must belong to this project')
    if o.element and o.wbs and o.element.wbs_id and o.element.wbs_id!=o.wbs_id:raise DomainError('Element/WBS mismatch')
    if o.stage and o.element_id!=o.stage.element_id:raise DomainError('Source stage must belong to the chosen element')
    if o.wo and o.wo.status not in ['released','closed']:raise DomainError('Choose a released work order')
    if o.drawing and o.drawing.status not in ['issued','superseded']:raise DomainError('Choose an issued drawing revision')


@transaction.atomic
def record_create(user,authz,project,data):
    p=lock(project);data=dict(data);prior=data.pop('supersedes',None)
    o=QualityRecord(org=p.org,entity=p.entity,project=p,created_by=user,updated_by=user,**data);need(authz,o,'create_draft')
    if prior:
        prior=QualityRecord.objects.select_for_update().get(pk=prior.pk)
        for field in ['wbs','wo','element','drawing','stage','source','plan','site']:
            if getattr(o,field+'_id') is None:setattr(o,field,getattr(prior,field))
            elif getattr(o,field+'_id')!=getattr(prior,field+'_id'):raise DomainError('A correction must retain its original engineering scope and sources',code='REVISION_SCOPE',status=409)
        if o.age_days is None:o.age_days=prior.age_days
    validate_links(o)
    if o.kind not in KINDS or not o.title.strip() or not o.location.strip() or o.on>business_date():raise DomainError('Choose record type, title, location and elapsed capture date')
    if o.kind!='ncr':
        if not o.plan or (o.plan.status!='approved' and not (prior and o.plan.status=='superseded')) or o.plan.kind!=('concrete' if o.kind in ['pour','cube'] else o.kind):raise DomainError('Choose an approved applicable engineering test plan')
        o.criteria_snapshot=prior.criteria_snapshot if prior else plan_snapshot(o.plan)
    if o.kind=='cube':
        if not o.source or o.source.kind!='pour' or o.source.status!='posted':raise DomainError('Cube test must reference an actual recorded pour')
        if o.plan_id!=o.source.plan_id or o.age_days not in o.source.criteria_snapshot['configuration']['cubeAges']:raise DomainError('Retest must use the actual pour plan and configured sample age')
        o.criteria_snapshot=o.source.criteria_snapshot
        if not prior:raise DomainError('Cube tests are scheduled by actual pour; create a reasoned revision to retest',code='SCHEDULED_TEST_REQUIRED',status=409)

    if prior:
        prior=QualityRecord.objects.select_for_update().get(pk=prior.pk)
        if prior.project_id!=p.pk or prior.kind!=o.kind or prior.status not in ['approved','posted'] or not o.revision_reason.strip():raise DomainError('Revise a signed same-kind record with a reason')
        if QualityRecord.objects.filter(supersedes=prior,status__in=['draft','returned','in_review','approved','posted']).exists():raise DomainError('A later revision already exists',status=409)
        if prior.kind=='pour' and prior.status=='posted':raise DomainError('Actual pour details are immutable; use NCR disposition for corrections',code='POUR_POSTED',status=409)
        if o.kind=='cube' and (o.source_id!=prior.source_id or o.age_days!=prior.age_days):raise DomainError('Retest must retain its original pour and age')
        o.supersedes=prior;o.revision=prior.revision+1
    o.document_no=next_document_no(p.entity,'NCR' if o.kind=='ncr' else 'BQR');changed(o,user,'create');return o


@transaction.atomic
def record_update(user,authz,o,version,data):
    lock(o.project);o=QualityRecord.objects.select_for_update().get(pk=o.pk);check_version(o,version);need(authz,o,'edit_draft')
    if o.status not in EDITABLE:raise DomainError('Signed record is frozen; create a reasoned revision',code='NOT_EDITABLE',status=409)
    for k,v in data.items():setattr(o,k,v)
    validate_links(o)
    if o.on>business_date():raise DomainError('Capture date cannot be in the future')
    changed(o,user,'update');return o


def assess(o):
    if not o.reference.strip():raise DomainError('Record the drawing / laboratory / authority reference')
    if not file_snapshot(o):raise DomainError('Complete the inspection / laboratory evidence upload',code='PROOF_REQUIRED',status=409)
    if o.kind=='ncr':
        if not o.data.get('cause') or not o.data.get('disposition') or not o.data.get('correctiveAction'):raise DomainError('NCR requires cause, engineering disposition and corrective action')
        if o.source and o.source.kind=='cube':
            testid=o.data.get('retestId')
            retest=QualityRecord.objects.filter(pk=testid,kind='cube',status='approved',result='passed',project=o.project).first() if testid else None
            if not retest or retest.source_id!=o.source.source_id or retest.age_days!=o.source.age_days:raise DomainError('Failed cube disposition requires an independently approved passing retest for the same pour and age',code='RETEST_REQUIRED',status=409)
        elif o.source and o.source.result=='failed':
            testid=o.data.get('retestId');retest=QualityRecord.objects.filter(pk=testid,status='approved',result='passed',project=o.project,kind=o.source.kind,supersedes=o.source).first() if testid else None
            if not retest:raise DomainError('A failed test requires an independently approved passing revision',code='RETEST_REQUIRED',status=409)
        return 'passed'
    if o.kind=='pour':
        if not o.drawing or not o.data.get('mixDesign'):raise DomainError('Issued drawing and approved mix-design reference are required')
        checks=o.data.get('prechecks',{})
        if any(not checks.get(k) for k in ['reinforcement','formwork','embedments','access','sampling','mixApproved']):raise DomainError('Pass reinforcement, formwork, embedments, access, sampling and mix-design pre-pour checks',code='PREPOUR_INCOMPLETE',status=409)
    if o.kind=='cube':
        if not o.source or not o.source.actual_on or o.age_days is None or o.on<o.source.actual_on+timedelta(days=o.age_days):raise DomainError('Test date precedes the configured elapsed cube age',code='EARLY_TEST',status=409)
        count=o.criteria_snapshot['configuration'].get('samplesPerAge',0)
        if len(o.data.get('samples',[]))<count:raise DomainError('Record all required cube samples',code='SAMPLES_REQUIRED',status=409)
        if not o.data.get('laboratory') or not o.data.get('machineCalibration'):raise DomainError('Laboratory and testing machine calibration references are required')
    if o.kind=='pile' and (not o.element or o.element.element_type!='pile' or not o.data.get('method') or not o.data.get('equipmentCalibration')):raise DomainError('Pile element, test method and equipment calibration reference required')
    if o.kind=='bearing' and (not o.element or o.element.element_type not in ['bearing','expansion_joint'] or not o.drawing or not o.data.get('installedId')):raise DomainError('Bearing / joint element, installed identity and issued drawing required')
    criteria=[c for c in o.criteria_snapshot.get('criteria',[]) if c.get('phase',o.kind)==o.kind]
    if not criteria:raise DomainError('Approved plan has no criteria for this test phase')
    sets=o.data.get('samples',[]) if o.kind=='cube' else [o.data.get('results',{})]
    failed=[]
    for i,values in enumerate(sets):
        if o.kind=='cube' and (not values.get('sampleId') or not values.get('values')):raise DomainError('Each cube requires a unique sample identity and measured results')
        readings=values.get('values',{}) if o.kind=='cube' else values
        for c in criteria:
            v=readings.get(c['key'])
            if v is None or v=='':raise DomainError(f"Record {c['label']} for sample {i+1}",code='RESULT_REQUIRED',status=409)
            if c['type']=='check':passed=v is True
            else:
                n=num(v,c['label']);passed=(c.get('minimum') is None or n>=num(c['minimum'],'Minimum')) and (c.get('maximum') is None or n<=num(c['maximum'],'Maximum'))
            if not passed:failed.append(c['label'])
    if o.kind=='cube' and len({r['sampleId'] for r in sets})!=len(sets):raise DomainError('Cube sample identities must be unique')
    o.data={**o.data,'failedCriteria':sorted(set(failed))}
    return 'failed' if failed else 'passed'


def ensure_ncr(o):
    if QualityRecord.objects.filter(source=o,kind='ncr',supersedes__isnull=True).exists():return
    n=QualityRecord(org=o.org,entity=o.entity,project=o.project,site=o.site,wbs=o.wbs,wo=o.wo,element=o.element,drawing=o.drawing,source=o,kind='ncr',title=f'Non-conformance: {o.document_no}',location=o.location,on=business_date(),reference=o.document_no,data={'sourceResult':'failed','failedCriteria':o.data.get('failedCriteria',[])},criteria_snapshot=o.criteria_snapshot,created_by=o.created_by,updated_by=o.created_by)
    n.document_no=next_document_no(o.entity,'NCR');changed(n,o.created_by,'create')


@transaction.atomic
def record_transition(user,authz,o,version,action,note=''):
    lock(o.project);o=QualityRecord.objects.select_for_update().get(pk=o.pk);check_version(o,version)
    def submit(r):
        validate_links(r);r.result=assess(r);r.evidence=file_snapshot(r)
        if r.kind=='pour' and r.result!='passed':raise DomainError('Failed pre-pour criteria prevent pour clearance',code='PREPOUR_FAILED',status=409)
    def approve(r):
        if r.evidence!=file_snapshot(r):raise DomainError('Evidence changed during review; return and resubmit',code='SOURCE_CHANGED',status=409)
        result=assess(r)
        if result!=r.result:raise DomainError('Test basis changed during review; resubmit',code='SOURCE_CHANGED',status=409)
        r.signed_at=timezone.now();r.signed_by=user
        if r.kind=='ncr':r.closure={'at':timezone.now().isoformat(),'by':str(user.pk),'note':note,'disposition':r.data}
        elif r.result=='failed':ensure_ncr(r)
    decide(user,authz,o,action,note,on_submit=submit,on_approve=approve,final_status='closed' if o.kind=='ncr' else 'approved');return o


@transaction.atomic
def record_pour(user,authz,o,version,on,volume,batch):
    lock(o.project);o=QualityRecord.objects.select_for_update().get(pk=o.pk);check_version(o,version);need(authz,o,'execute')
    if o.kind!='pour' or o.status!='approved' or o.result!='passed':raise DomainError('Actual pouring requires independent pre-pour clearance',code='POUR_NOT_CLEARED',status=409)
    if on<o.on or on>business_date() or not batch.strip():raise DomainError('Actual pour date and batch reference are required')
    volume=num(volume,'Actual concrete volume',True)
    o.actual_on=on;o.actual_volume=volume;o.batch_reference=batch.strip();o.status='posted';changed(o,user,'record_pour')
    for age in o.criteria_snapshot['configuration']['cubeAges']:
        t=QualityRecord(org=o.org,entity=o.entity,project=o.project,site=o.site,wbs=o.wbs,wo=o.wo,element=o.element,drawing=o.drawing,plan=o.plan,source=o,kind='cube',title=f'{age}-day cube test · {o.document_no}',location=o.location,on=on,due_on=on+timedelta(days=age),age_days=age,criteria_snapshot=o.criteria_snapshot,created_by=user,updated_by=user)
        t.document_no=next_document_no(o.entity,'BQR');changed(t,user,'schedule')
    return o


def evidence_locked(file_id):
    return QualityRecord.objects.filter(evidence__contains=[{'fileId':str(file_id)}]).exclude(status__in=EDITABLE).exists()
