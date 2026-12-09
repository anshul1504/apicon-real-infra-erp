"""QC01–04 acceptance: completion holds, exact response evidence, escalation dedupe and historical wording."""
import io,uuid
from datetime import timedelta
from decimal import Decimal
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from core.models import Project,OutboxEvent
from core.services import DomainError,business_date
from iam.models import User,RoleAssignment
from quality.models import Inspection,InspectionRevision,EscalationNotice
from quality.gates import require_completion
from quality.services import generate_escalations

pytestmark=pytest.mark.django_db

def key():return {'HTTP_IDEMPOTENCY_KEY':str(uuid.uuid4())}
def p():return Project.objects.get(code='SKY')
def create(c,path,body,k=None):
 r=c.post('/api/v1/'+path,body,format='json',**(k or key()));assert r.status_code==201,r.data;return r.data

def act(c,path,d,action,note=''):
 current=c.get('/api/v1/'+path+'/'+d['id']);assert current.status_code==200,current.data
 return c.post('/api/v1/'+path+'/'+d['id']+'/transitions',{'expectedVersion':current.data['version'],'action':action,'note':note},format='json')
def approved_template(client_for,items=None,stages=None,prior=None):
 body={'projectId':str(p().pk),'title':'Pier concrete inspection','items':items or [{'id':'surface','question':'Original formwork line and level','mandatory':True,'severity':'medium','blockCompletion':True}],'escalationStages':stages or []}
 if prior:body['supersedesId']=prior['id']
 d=create(client_for('qa.sky'),'quality-templates',body)
 assert act(client_for('qa.sky'),'quality-templates',d,'submit').status_code==200
 r=act(client_for('qa.lead'),'quality-templates',d,'approve');assert r.status_code==200,r.data;return r.data

def inspection(client_for,t=None,**extra):
 t=t or approved_template(client_for)
 return create(client_for('qa.sky'),'quality-inspections',{'projectId':str(p().pk),'templateId':t['id'],'clientDraftId':str(uuid.uuid4()),'location':'Pier P1 / cap formwork','inspectedOn':str(business_date()),**extra})

def attach(c,d,owner='quality.inspection'):
 b=io.BytesIO();Image.new('RGB',(24,24),'white').save(b,format='PNG')
 f=create_file=c.post('/api/v1/files/uploads',{'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('inspection.png',b.getvalue(),content_type='image/png')},format='multipart')
 assert f.status_code==201,f.data;f=f.data
 done=c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json');assert done.status_code==200,done.data
 return {'fileId':f['id'],'capturedAt':timezone.now().isoformat(),'location':'Pier P1','checksum':f['checksum']}

def respond(client_for,d,outcome='fail',photos=None,remark='Surface tolerance failure',value=None):
 c=client_for('qa.sky');current=c.get('/api/v1/quality-inspections/'+d['id']).data
 row={'itemId':'surface','outcome':outcome,'remark':remark,'photos':[{k:v for k,v in x.items() if k!='checksum'} for x in photos or []]}
 if value is not None:row['value']=value
 r=c.patch('/api/v1/quality-inspections/'+d['id'],{'expectedVersion':current['version'],'responses':[row]},format='json');assert r.status_code==200,r.data;return r.data


def failed_inspection(client_for,**extra):
 d=inspection(client_for,**extra);d=respond(client_for,d)
 r=act(client_for('qa.sky'),'quality-inspections',d,'submit');assert r.status_code==200,r.data;return r.data


def test_failed_mandatory_check_blocks_completion_and_reinspection_clears_hold(seeded,client_for):
 t=approved_template(client_for,[{'id':'surface','question':'Level tolerance','mandatory':True,'severity':'medium','blockCompletion':True,'raiseSnag':True}])
 d=failed_inspection(client_for,t=t);i=Inspection.objects.get(pk=d['id'])
 with pytest.raises(DomainError) as exc:require_completion(p())
 assert exc.value.code=='QC_COMPLETION_BLOCKED'
 from snags.models import Snag
 assert Snag.objects.filter(source_id=i.pk).count()==1
 assert act(client_for('qa.sky'),'quality-inspections',d,'approve').status_code==403
 assert act(client_for('qa.lead'),'quality-inspections',d,'approve').status_code==200
 assert act(client_for('qa.sky'),'quality-inspections',d,'revise','Rectification completed').status_code==200
 respond(client_for,d,'pass',remark='Level checked after rectification')
 assert act(client_for('qa.sky'),'quality-inspections',d,'submit').status_code==200
 assert act(client_for('qa.lead'),'quality-inspections',d,'approve').status_code==200
 require_completion(p())
 assert InspectionRevision.objects.filter(inspection=i).count()==2


def test_missing_photo_preserves_draft_and_exact_revision_survives_resubmission(seeded,client_for):
 c=client_for('qa.sky');t=approved_template(client_for,[{'id':'surface','question':'Critical reinforcement check','severity':'critical','mandatory':True,'blockCompletion':True}]);d=inspection(client_for,t)
 respond(client_for,d)
 bad=act(c,'quality-inspections',d,'submit');assert bad.status_code==422 and bad.data['code']=='PHOTO_REQUIRED'
 assert c.get('/api/v1/quality-inspections/'+d['id']).data['status']=='draft'
 assert not InspectionRevision.objects.filter(inspection_id=d['id']).exists()
 photo=attach(c,d);respond(client_for,d,photos=[photo]);assert act(c,'quality-inspections',d,'submit').status_code==200
 assert act(client_for('qa.lead'),'quality-inspections',d,'return','Capture rectification evidence').status_code==200
 newer=attach(c,d);respond(client_for,d,'pass',[newer],'Rechecked')
 assert act(c,'quality-inspections',d,'submit').status_code==200
 assert act(client_for('qa.lead'),'quality-inspections',d,'approve').status_code==200
 history=c.get('/api/v1/quality-inspections/'+d['id']).data['revisions']
 assert history[0]['snapshot']['responses'][0]['photos'][0]['fileId']==photo['fileId']
 assert history[0]['snapshot']['responses'][0]['photos'][0]['checksum']==photo['checksum']
 assert history[1]['snapshot']['responses'][0]['photos'][0]['fileId']==newer['fileId']
 assert act(c,'quality-inspections',d,'revise','Additional approved inspection evidence review').status_code==200
 f=c.get('/api/v1/files?ownerType=quality.inspection&ownerId='+d['id']).data['items'];old=next(x for x in f if x['id']==photo['fileId'])
 assert c.delete('/api/v1/files/'+photo['fileId'],{'expectedVersion':old['version'],'reason':'Discard old proof'},format='json').data['code']=='EVIDENCE_LOCKED'


def test_version_report_keeps_original_questions_thresholds_and_signatures(seeded,client_for):
 t=approved_template(client_for,[{'id':'surface','question':'Original numeric check','minimum':'2','maximum':'4','unit':'mm','mandatory':True,'severity':'medium','blockCompletion':True}]);d=inspection(client_for,t)
 respond(client_for,d,'pass',value='3',remark='Measured at centreline');assert act(client_for('qa.sky'),'quality-inspections',d,'submit').status_code==200
 assert act(client_for('qa.lead'),'quality-inspections',d,'approve').status_code==200
 approved_template(client_for,[{'id':'surface','question':'Changed engineering question','minimum':'5','maximum':'8','unit':'mm','mandatory':True,'severity':'medium','blockCompletion':True}],prior=t)
 r=client_for('qa.lead').get('/api/v1/quality-version-reports/'+d['id']);assert r.status_code==200,r.data
 assert r.data['comparison'][0]['left']['question']=='Original numeric check'
 assert r.data['comparison'][0]['left']['minimum']=='2'
 assert r.data['leftSignature']['reviewedBy'] and r.data['leftSignature']['decision']=='approved'
 exported=client_for('qa.lead').get('/api/v1/quality-version-reports/'+d['id']+'/export')
 assert exported.status_code==200 and 'Original numeric check' in exported.content.decode() and 'Changed engineering question' not in exported.content.decode()
 assert client_for('pm.met').get('/api/v1/quality-version-reports/'+d['id']).status_code==404


def test_escalation_scheduler_deduplicates_threshold_and_uses_configured_alternate(seeded,client_for):
 lead=User.objects.get(username='qa.lead');pm=User.objects.get(username='pm.sky')
 stages=[{'trigger':'critical','afterHours':0,'recipientId':str(lead.pk),'alternateId':str(pm.pk)},{'trigger':'overdue','afterHours':24,'recipientId':str(lead.pk),'alternateId':str(pm.pk)}]
 t=approved_template(client_for,[{'id':'surface','question':'Critical check','severity':'critical','mandatory':True,'blockCompletion':True}],stages)
 d=inspection(client_for,t);photo=attach(client_for('qa.sky'),d);respond(client_for,d,photos=[photo]);assert act(client_for('qa.sky'),'quality-inspections',d,'submit').status_code==200
 assert EscalationNotice.objects.filter(inspection_id=d['id']).count()==1
 assert generate_escalations()==0
 lead.is_active=False;lead.save(update_fields=['is_active'])
 now=timezone.now()+timedelta(hours=25);assert generate_escalations(now)==1 and generate_escalations(now)==0
 notice=EscalationNotice.objects.get(inspection_id=d['id'],stage=2);assert notice.recipient_id==pm.pk and notice.recipient_snapshot['usedAlternate']
 assert notice.delivery_state=='queued_internal'
 assert OutboxEvent.objects.filter(topic='qc_escalation.queued').count()==2
 r=client_for('pm.sky').post(f'/api/v1/quality-escalations/{notice.pk}/acknowledge',{'expectedVersion':notice.version},format='json');assert r.status_code==200 and r.data['deliveryState']=='acknowledged_internal'


def test_client_draft_retries_scope_stale_and_numeric_validation(seeded,client_for):
 t=approved_template(client_for,[{'id':'surface','question':'Measured level','minimum':'2','maximum':'4','severity':'medium','mandatory':True}]);c=client_for('qa.sky')
 body={'projectId':str(p().pk),'templateId':t['id'],'clientDraftId':str(uuid.uuid4()),'location':'Pier P2','inspectedOn':str(business_date())};k=key();d=create(c,'quality-inspections',body,k)
 assert c.post('/api/v1/quality-inspections',body,format='json',**k).data['id']==d['id']
 assert c.post('/api/v1/quality-inspections',body,format='json',**key()).data['id']==d['id']
 assert c.post('/api/v1/quality-inspections',{**body,'location':'Changed'},format='json',**key()).status_code==409
 assert client_for('pm.met').get('/api/v1/quality-inspections/'+d['id']).status_code==404
 assert c.patch('/api/v1/quality-inspections/'+d['id'],{'expectedVersion':999,'remarks':'stale'},format='json').status_code==409
 respond(client_for,d,'pass',value='8');assert act(c,'quality-inspections',d,'submit').status_code==422
 from projects.tests.test_schedule import setup,add
 planner,_,schedule=setup(client_for);add(planner,schedule,key='QC_ACTIVITY',name='Quality activity',duration=1)
 linked=c.post('/api/v1/quality-inspections',{**body,'clientDraftId':str(uuid.uuid4()),'activityKey':'QC_ACTIVITY'},format='json',**key());assert linked.status_code==201,linked.data
 invalid=c.post('/api/v1/quality-inspections',{**body,'clientDraftId':str(uuid.uuid4()),'activityKey':'OTHER_PROJECT'},format='json',**key());assert invalid.status_code==422,invalid.data
 choices=c.get('/api/v1/quality-inspections/choices?project='+str(p().pk));assert choices.status_code==200,choices.data
 assert choices.data['templates'] and isinstance(choices.data['activities'],list)
 assert c.get('/api/v1/quality-inspections?dateFrom=not-a-date').status_code==422
 assert c.post('/api/v1/quality-inspections',{**body,'clientDraftId':str(uuid.uuid4()),'siteId':str(uuid.uuid4())},format='json',**key()).status_code==422


def test_independent_waiver_needs_authority_proof_and_current_revision(seeded,client_for):
 d=failed_inspection(client_for);c=client_for('qa.sky');w=create(c,'quality-waivers',{'inspectionId':d['id'],'reason':'Documented approved remedial concession'})
 assert act(c,'quality-waivers',w,'submit').data['code']=='PROOF_REQUIRED'
 attach(c,w,'quality.inspectionwaiver');assert act(c,'quality-waivers',w,'submit').status_code==200
 assert act(c,'quality-waivers',w,'approve','Self approved').status_code==403
 assert act(client_for('qa.lead'),'quality-waivers',w,'approve','').status_code==422
 r=act(client_for('qa.lead'),'quality-waivers',w,'approve','Concession reviewed with design authority');assert r.status_code==200,r.data
 require_completion(p())


def test_template_recipient_scope_and_csv_formula_masking(seeded,client_for):
 c=client_for('qa.sky');other=User.objects.get(username='pm.met')
 body={'projectId':str(p().pk),'title':'Bad recipient','items':[{'id':'a','question':'Check'}],'escalationStages':[{'trigger':'critical','afterHours':0,'recipientId':str(other.pk)}]}
 assert c.post('/api/v1/quality-templates',body,format='json',**key()).status_code==422
 t=approved_template(client_for);d=inspection(client_for,t,location='=UNTRUSTED()');respond(client_for,d,'pass',remark='Checked');assert act(c,'quality-inspections',d,'submit').status_code==200
 csv=c.get('/api/v1/quality-inspections/export?project='+str(p().pk));assert csv.status_code==200 and "'=UNTRUSTED()" in csv.content.decode('utf-8-sig')
 assert client_for('vendor.western').get('/api/v1/quality-inspections/'+d['id']).status_code==404
