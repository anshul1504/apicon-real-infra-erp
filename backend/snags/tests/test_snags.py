"""SN-01–03 acceptance: preserved drafts, scoped assignment and independent verified closure."""
import csv,io,uuid
from datetime import timedelta
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from core.models import Project,OutboxEvent
from iam.models import RoleAssignment,User
from snags.models import Snag,SnagNotice
from snags.services import escalate,evidence_locked
from snags.gates import require_completion,evidence_snapshot
from core.services import DomainError

pytestmark=pytest.mark.django_db
API='/api/v1/quality-snags'
WAPI='/api/v1/quality-snag-waivers'

def key():return {'HTTP_IDEMPOTENCY_KEY':str(uuid.uuid4())}
def project():return Project.objects.get(code='SKY')
def body():
 p=project();return {'projectId':str(p.pk),'clientDraftId':str(uuid.uuid4()),'siteId':str(p.sites.first().pk),'summary':'Pile cap cover defect','location':'Pier P3 north face','severity':'critical','category':'workmanship','blocking':True,'capturedAt':timezone.now().isoformat()}
def create(client_for):
 c=client_for('eng.sky');r=c.post(API,body(),format='json',**key());assert r.status_code==201,r.data;return c,r.data

def photo(c,d,name='snag.png',owner='snags.snag'):
 b=io.BytesIO();Image.new('RGB',(24,24),'white').save(b,format='PNG')
 r=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile(name,b.getvalue(),content_type='image/png')},format='multipart');assert r.status_code==201,r.data
 f=r.data;r=c.post('/api/v1/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']},format='json');assert r.status_code==200,r.data;return f

def act(c,d,action,**extra):
 current=c.get(API+'/'+d['id']);assert current.status_code==200,current.data
 return c.post(API+'/'+d['id']+'/transitions',{'expectedVersion':current.data['version'],'action':action,**extra},format='json')
def submit(client_for):
 c,d=create(client_for);f=photo(c,d);r=act(c,d,'submit',photoIds=[f['id']]);assert r.status_code==200,r.data;return c,r.data,f

def assign(client_for,d,**extra):
 c=client_for('pm.sky');current=c.get(API+'/'+d['id']).data
 data={'expectedVersion':current['version'],'assigneeId':str(User.objects.get(username='qa.sky').pk),'verifierId':str(User.objects.get(username='pm.sky').pk),'dueAt':(timezone.now()+timedelta(days=2)).isoformat(),'watchers':[],'note':'Repair before next pour','escalationStages':[{'afterHours':0,'roles':['PROJECT_MANAGER','QA_LEAD']}],**extra}
 return c.post(API+'/'+d['id']+'/assign',data,format='json')

def test_failed_upload_preserves_draft_and_exact_client_retry(seeded,client_for):
 c=client_for('eng.sky');payload=body();k=key();r=c.post(API,payload,format='json',**k);assert r.status_code==201,r.data;d=r.data
 assert c.post(API,payload,format='json',**k).data['id']==d['id']
 assert c.post(API,payload,format='json',**key()).data['id']==d['id']
 assert c.post(API,{**payload,'summary':'changed retry'},format='json',**key()).status_code==409
 bad=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':'snags.snag','ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('bad.png',b'not-an-image',content_type='image/png')},format='multipart');assert bad.status_code==422
 missing=act(c,d,'submit',photoIds=[]);assert missing.status_code==409 and missing.data['code']=='MISSING_EVIDENCE'
 assert c.get(API+'/'+d['id']).data['status']=='draft'
 edited=c.patch(API+'/'+d['id'],{'expectedVersion':d['version'],'summary':'Repair cover at P3'},format='json');assert edited.status_code==200,edited.data
 assert c.post(API,payload,format='json',**key()).data['id']==d['id']
 assert c.post(API,payload,format='json',**key()).data['summary']=='Repair cover at P3'
 assert c.patch(API+'/'+d['id'],{'expectedVersion':d['version'],'description':'stale'},format='json').status_code==409
 assert client_for('pm.met').get(API+'/'+d['id']).status_code==404
 assert client_for('vendor.western').get(API+'/'+d['id']).status_code==404
 RoleAssignment.objects.filter(user__username='eng.sky').delete()
 assert c.post(API,payload,format='json',**k).status_code==404


def test_assignment_rejects_outside_project_and_preserves_original_sla(seeded,client_for):
 _,d,_=submit(client_for)
 bad=assign(client_for,d,assigneeId=str(User.objects.get(username='pm.met').pk));assert bad.status_code==422 and bad.data['code']=='ASSIGNEE_OUT_OF_SCOPE'
 bad=assign(client_for,d,assigneeId=str(User.objects.get(username='pm.sky').pk));assert bad.status_code==409 and bad.data['code']=='SELF_VERIFICATION'
 bad=assign(client_for,d,watchers=[str(User.objects.get(username='pm.met').pk)]);assert bad.status_code==422
 assigned=assign(client_for,d);assert assigned.status_code==200,assigned.data
 a=assigned.data;assert a['status']=='assigned' and a['originalDueAt']==a['dueAt']
 later=assign(client_for,a,dueAt=(timezone.now()+timedelta(days=4)).isoformat(),note='Repair material delivery approved delay');assert later.status_code==200,later.data
 assert later.data['originalDueAt']==a['originalDueAt'] and later.data['dueAt']!=a['dueAt']
 assert len([h for h in later.data['history'] if h['action']=='assign'])==2
 assert act(client_for('eng.sky'),a,'acknowledge').status_code==403
 assert any(n['trigger']=='assignment' and n['deliveryState']=='queued' for n in later.data['notices'])


def test_assignee_cannot_self_verify_and_prior_photos_survive_reopen(seeded,client_for):
 _,d,initial=submit(client_for);a=assign(client_for,d);assert a.status_code==200,a.data;d=a.data
 qa=client_for('qa.sky');pm=client_for('pm.sky')
 assert act(qa,d,'start').status_code==422
 assert act(qa,d,'acknowledge').status_code==200
 assert act(qa,d,'start').data['status']=='in_progress'
 fix=photo(qa,d,'repair.png');r=act(qa,d,'ready',note='Cover repaired and checked',photoIds=[fix['id']]);assert r.status_code==200,r.data
 assert act(qa,d,'verify',note='self verified').status_code==403
 signed=act(pm,d,'verify',note='Repair independently inspected');assert signed.status_code==200,signed.data
 assert signed.data['status']=='closed' and signed.data['closedAt'] and signed.data['approvals'][-1]['status']=='approved'
 assert evidence_locked(initial['id']) and evidence_locked(fix['id'])
 assert act(pm,d,'reopen',note='Defect recurring',resolutionSteps='').status_code==422
 reopened=act(pm,d,'reopen',note='Defect recurring',resolutionSteps='Remove loose repair and repeat cure');assert reopened.status_code==200,reopened.data
 next_fix=photo(qa,d,'repair.png');r=act(qa,d,'ready',note='Repaired with approved method',photoIds=[next_fix['id']]);assert r.status_code==200,r.data
 assert r.data['fixEvidence'][0]['fileId']==next_fix['id']
 assert any(h.get('evidence') and h['evidence'][0]['fileId']==fix['id'] for h in r.data['history'])
 assert qa.get('/api/v1/files/'+fix['id']+'/download').status_code==200
 denied=qa.delete('/api/v1/files/'+fix['id'],{'expectedVersion':fix['version'],'reason':'Hide earlier evidence'},format='json');assert denied.status_code in (404,409)
 assert act(pm,d,'verify',note='Repeat repair verified').data['status']=='closed'


def test_blocking_gate_requires_independent_workflow_waiver(seeded,client_for):
 eng,d,_=submit(client_for);a=assign(client_for,d);assert a.status_code==200,a.data;d=a.data;p=project()
 with pytest.raises(DomainError) as exc:require_completion(p)
 assert exc.value.code=='BLOCKING_SNAGS'
 r=eng.post(WAPI,{'snagId':d['id'],'reason':'IE authorised deferred cosmetic repair','riskControls':'Barricade and monitor under IE instruction'},format='json',**key());assert r.status_code==201,r.data;v=r.data
 vf=photo(eng,v,'authority.png','snags.snagwaiver')
 def decide(c,action,note=''):
  current=c.get(WAPI+'/'+v['id']).data
  return c.post(WAPI+'/'+v['id']+'/transitions',{'expectedVersion':current['version'],'action':action,'note':note},format='json')
 assert decide(eng,'submit').status_code==200
 assert decide(eng,'approve','Self acceptance').status_code==403
 approved=decide(client_for('pm.sky'),'approve','IE instruction and controls independently verified');assert approved.status_code==200,approved.data
 assert approved.data['status']=='approved' and approved.data['evidence'][0]['checksum']==vf['checksum']
 require_completion(p);assert eng.get(API+'/'+d['id']).data['status']=='waived'
 frozen=evidence_snapshot(p);assert frozen[0]['waivers'][0]['approvedBy']
 assert evidence_locked(vf['id'])
 assert decide(client_for('pm.sky'),'approve','repeat').status_code==409


def test_repeated_scheduler_dedupes_thresholds_and_exports_match_scope(seeded,client_for):
 _,d,_=submit(client_for);r=assign(client_for,d);assert r.status_code==200,r.data
 s=Snag.objects.get(pk=d['id']);when=s.due_at+timedelta(hours=1)
 before=SnagNotice.objects.filter(trigger='overdue').count();new=escalate(when);assert new>0
 assert escalate(when)==0 and SnagNotice.objects.filter(trigger='overdue').count()==before+new
 assert OutboxEvent.objects.filter(topic='quality_snag.notification',source_event_id__contains='overdue').count()==new
 c=client_for('qa.sky');listed=c.get(API+f'?project={s.project_id}&severity=critical');export=c.get(API+f'/export?project={s.project_id}&severity=critical');assert export.status_code==200
 rows=list(csv.DictReader(io.StringIO(export.content.decode('utf-8-sig'))));assert len(rows)==len(listed.data['items'])==1
 assert rows[0]['documentNo']==d['documentNo'] and 'initialEvidence' in rows[0]
 assert client_for('pm.met').get(API+'/'+d['id']+'/export').status_code==404
 assert c.get(API+'?project='+str(s.project_id)+'&severity=minor').data['items']==[]
