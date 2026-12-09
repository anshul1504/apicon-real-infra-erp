"""Bridge QA acceptance: configured engineering limits, signed preclearance, test holds and immutable evidence."""
from datetime import timedelta
import uuid
import pytest
from core.models import Project
from core.services import business_date,DomainError
from iam.models import User
from projects.models import WbsNode,Drawing,DrawingRevision,StructureElement
from bridge_quality.models import QualityRecord
from bridge_quality.gates import require_completion,evidence_snapshot
from contracts.tests.test_execution import attach

pytestmark=pytest.mark.django_db
P='/api/v1/bridge-quality-plans';R='/api/v1/bridge-quality-records'
def key():return {'HTTP_IDEMPOTENCY_KEY':str(uuid.uuid4())}
def create(c,url,body):
 r=c.post(url,body,format='json',**key());assert r.status_code==201,r.data;return r.data

def act(c,url,d,action,note=''):
 now=c.get(url+'/'+d['id']);assert now.status_code==200,now.data
 return c.post(url+'/'+d['id']+'/transitions',{'action':action,'expectedVersion':now.data['version'],'note':note},format='json')

def project():return Project.objects.get(code='SKY')
def sources(kind='pile'):
 p=project();u=User.objects.get(username='qa.sky');w=WbsNode.objects.filter(project=p).first()
 e=StructureElement.objects.create(project=p,element_type=kind,code='BQ-'+uuid.uuid4().hex[:8],name='Bridge QA source',wbs=w,created_by=u)
 drawing=Drawing.objects.create(project=p,number='BQ/'+uuid.uuid4().hex[:8],number_key=uuid.uuid4().hex,title='Issued QA source drawing',discipline='structural',drawing_type='structural',created_by=u)
 revision=DrawingRevision.objects.create(org=p.org,entity=p.entity,project=p,drawing=drawing,revision_code='R0',status='issued',created_by=u,updated_by=u)
 return e,revision,w

def plan(client_for,kind='concrete',minimum='40',prior=None):
 p=project();criteria=[{'phase':'pour','key':'slump','label':'Approved slump','type':'number','unit':'mm','minimum':'60','maximum':'100'},{'phase':'cube','key':'strength','label':'Specified sample strength','type':'number','unit':'MPa','minimum':minimum}] if kind=='concrete' else [{'phase':kind,'key':'deflection','label':'Specified deflection','type':'number','unit':'mm','maximum':'4'}]
 body={'projectId':str(p.pk),'kind':kind,'title':'Approved project test plan','specification':'Client-approved ITP / example engineering criteria','criteria':criteria,'configuration':{'cubeAges':[7,28],'samplesPerAge':2} if kind=='concrete' else {}}
 if prior:body.update(supersedesId=prior['id'],revisionReason='Engineer-approved revised acceptance specification')
 c=client_for('qa.sky');d=create(c,P,body);assert act(c,P,d,'submit').status_code==200
 r=act(client_for('qa.lead'),P,d,'approve');assert r.status_code==200,r.data;return r.data

def approved_record(client_for,body):
 c=client_for('qa.sky');d=create(c,R,body);attach(c,d,'bridge_quality.qualityrecord');r=act(c,R,d,'submit');assert r.status_code==200,r.data
 r=act(client_for('qa.lead'),R,d,'approve');assert r.status_code==200,r.data;return r.data

def pour(client_for):
 e,d,w=sources();p=project();spec=plan(client_for)
 record=approved_record(client_for,{'projectId':str(p.pk),'kind':'pour','title':'Pier P3 concrete pour','reference':'ITP/P3/001','location':'Pier P3','on':str(business_date()-timedelta(days=30)),'planId':spec['id'],'elementId':str(e.pk),'drawingId':str(d.pk),'wbsId':str(w.pk),'data':{'mixDesign':'MIX/QA/APPROVED','prechecks':{k:True for k in ['reinforcement','formwork','embedments','access','sampling','mixApproved']},'results':{'slump':'80'}}})
 c=client_for('qa.sky');r=c.post(R+'/'+record['id']+'/record-pour',{'expectedVersion':record['version'],'on':str(business_date()-timedelta(days=30)),'volume':'12.500','batch':'BATCH-001 / DC-001'},format='json');assert r.status_code==200,r.data
 return r.data,spec,w

def cube_data(strength='45'):
 return {'laboratory':'Accredited client laboratory','machineCalibration':'CAL/2026/001','samples':[{'sampleId':'C1','values':{'strength':strength}},{'sampleId':'C2','values':{'strength':strength}}]}

def test_approved_criteria_revision_never_rewrites_existing_pour_and_scheduled_tests(seeded,client_for):
 d,old,w=pour(client_for);new=plan(client_for,minimum='55',prior=old)
 assert new['revision']==1 and old['criteria'][1]['minimum']=='40'
 assert client_for('qa.sky').get(P+'/'+old['id']).data['status']=='superseded'
 stored=client_for('qa.sky').get(R+'/'+d['id']).data
 assert stored['criteriaSnapshot']['criteria'][1]['minimum']=='40'
 tests=QualityRecord.objects.filter(source_id=d['id'],kind='cube');assert set(tests.values_list('age_days',flat=True))=={7,28}
 assert all(t.criteria_snapshot['configuration']['samplesPerAge']==2 for t in tests)
 assert client_for('qa.sky').patch(P+'/'+old['id'],{'expectedVersion':old['version'],'title':'Silently overwrite'},format='json').status_code==409
 assert client_for('qa.sky').post(R+'/'+d['id']+'/record-pour',{'expectedVersion':d['version'],'on':str(business_date()),'volume':'10','batch':'Again'},format='json').status_code==409


def test_failed_cube_creates_blocking_ncr_and_passing_retest_requires_independent_disposition(seeded,client_for):
 d,spec,w=pour(client_for);c=client_for('qa.sky');tests=list(QualityRecord.objects.filter(source_id=d['id'],kind='cube').order_by('age_days'))
 for idx,t in enumerate(tests):
  r=c.patch(R+'/'+str(t.pk),{'expectedVersion':t.version,'on':str(business_date()),'reference':'LAB/001','data':cube_data('30' if idx==0 else '45')},format='json');assert r.status_code==200,r.data
  v=r.data;attach(c,v,'bridge_quality.qualityrecord');assert act(c,R,v,'submit').status_code==200
  r=act(client_for('qa.lead'),R,v,'approve');assert r.status_code==200,r.data
  if idx==0:failed=r.data
 n=QualityRecord.objects.get(source_id=failed['id'],kind='ncr');assert n.status=='draft'
 with pytest.raises(DomainError) as exc:require_completion(project(),wbs=w)
 assert exc.value.code=='BRIDGE_QUALITY_HOLD'
 original=QualityRecord.objects.get(pk=failed['id'])
 other_wbs=WbsNode.objects.filter(project=project()).exclude(pk=w.pk).first();assert other_wbs
 moved=c.post(R,{'projectId':str(project().pk),'kind':'cube','title':'Attempt to move correction scope','reference':'LAB/BAD','location':original.location,'on':str(business_date()),'planId':spec['id'],'sourceId':d['id'],'ageDays':7,'supersedesId':failed['id'],'revisionReason':'Attempted unrelated scope','wbsId':str(other_wbs.pk),'data':cube_data('46')},format='json',**key())
 assert moved.status_code==409 and moved.data['code']=='REVISION_SCOPE'
 ret=approved_record(client_for,{'projectId':str(project().pk),'kind':'cube','title':'Independent re-test','reference':'LAB/RETEST/001','location':original.location,'on':str(business_date()),'planId':spec['id'],'sourceId':d['id'],'ageDays':7,'supersedesId':failed['id'],'revisionReason':'Engineer-directed confirmatory retest','wbsId':str(w.pk),'data':cube_data('46')})
 nd=client_for('qa.sky').get(R+'/'+str(n.pk)).data;attach(c,nd,'bridge_quality.qualityrecord')
 r=c.patch(R+'/'+str(n.pk),{'expectedVersion':nd['version'],'data':{'cause':'Sampling issue investigated','disposition':'Accept following independent passing retest','correctiveAction':'Sampling procedure re-trained','retestId':ret['id']}},format='json');assert r.status_code==200,r.data
 assert act(c,R,nd,'submit').status_code==200
 assert act(c,R,nd,'approve').status_code==403
 assert act(client_for('qa.lead'),R,nd,'approve','Independent retest and corrective action verified').data['status']=='closed'
 require_completion(project(),wbs=w)
 snapshot=evidence_snapshot(project(),wbs=w);assert any(x['kind']=='ncr' and x['closure']['disposition']['retestId']==ret['id'] for x in snapshot)
 assert QualityRecord.objects.get(pk=failed['id']).result=='failed'


def test_preclearance_upload_failure_scope_versions_and_exact_replay(seeded,client_for):
 spec=plan(client_for);e,d,w=sources();c=client_for('qa.sky');body={'projectId':str(project().pk),'kind':'pour','title':'Pre-pour inspection','location':'P3','reference':'PRE/001','on':str(business_date()),'planId':spec['id'],'drawingId':str(d.pk),'elementId':str(e.pk),'wbsId':str(w.pk),'data':{'mixDesign':'MD-1','prechecks':{},'results':{'slump':'80'}}};k=key()
 r=c.post(R,body,format='json',**k);assert r.status_code==201,r.data;v=r.data
 assert c.post(R,body,format='json',**k).data['id']==v['id']
 assert c.post(R,{**body,'title':'different'},format='json',**k).status_code==409
 assert act(c,R,v,'submit').data['code']=='PROOF_REQUIRED'
 assert c.get(R+'/'+v['id']).data['status']=='draft'
 attach(c,v,'bridge_quality.qualityrecord');assert act(c,R,v,'submit').data['code']=='PREPOUR_INCOMPLETE'
 assert c.post(R+'/'+v['id']+'/record-pour',{'expectedVersion':v['version'],'on':str(business_date()),'volume':'1','batch':'B1'},format='json').data['code']=='POUR_NOT_CLEARED'
 assert c.patch(R+'/'+v['id'],{'expectedVersion':999,'title':'stale'},format='json').status_code==409
 assert client_for('pm.met').get(R+'/'+v['id']).status_code==404
 assert client_for('pm.met').get(R+'/'+v['id']+'/export').status_code==404
 assert client_for('vendor.western').get(R+'/'+v['id']).status_code==404
 assert c.get(R+'/'+v['id']+'/export').status_code==200
 filtered=c.get(R+'/export?project='+str(project().pk)+'&search='+v['documentNo']);assert filtered.status_code==200
 assert v['documentNo'] in filtered.content.decode('utf-8-sig')


def test_pile_and_bearing_configured_results_and_independent_signoff(seeded,client_for):
 p=project()
 for kind,etype in [('pile','pile'),('bearing','expansion_joint')]:
  spec=plan(client_for,kind);e,d,w=sources(etype)
  body={'projectId':str(p.pk),'kind':kind,'title':kind+' source inspection','reference':'REPORT/001','location':e.code,'on':str(business_date()),'planId':spec['id'],'elementId':str(e.pk),'drawingId':str(d.pk),'wbsId':str(w.pk),'data':{'results':{'deflection':'3'},'method':'static_load','equipmentCalibration':'LOAD/CAL/1','installedId':'INSTALLED-001'}}
  r=approved_record(client_for,body);assert r['result']=='passed' and r['signedBy']
  r2=client_for('qa.sky').patch(R+'/'+r['id'],{'expectedVersion':r['version'],'data':{'results':{'deflection':'0'}}},format='json');assert r2.status_code==409
  output=client_for('auditor').get(R+'/'+r['id']+'/export');assert output.status_code==200
  assert 'Specified deflection' in output.content.decode() and r['evidence'][0]['checksum'] in output.content.decode()
