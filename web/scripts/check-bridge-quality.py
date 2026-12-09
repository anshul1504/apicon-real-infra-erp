"""Bridge QA browser acceptance. Run from repo root with Playwright; JWTs stay in memory, artifacts in /tmp."""
import io,json,subprocess,uuid,os
from datetime import date,timedelta
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
BASE='http://localhost:5173';OUT=Path('/tmp/bridgelink-bridge-quality');OUT.mkdir(exist_ok=True)
code="""import json
from iam.models import User
from core.models import Project
from core.services import business_date
from rest_framework_simplejwt.tokens import RefreshToken
p=Project.objects.get(code='SKY');out={}
for name in ['qa.sky','qa.lead','eng.sky','pm.sky','auditor','pm.met','planner.sky']:
 u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'today':str(business_date())}
print(json.dumps(out))"""
users=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code]));uid=uuid.uuid4().hex[:8];views=0
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});errors=[];failures=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append(str(r.status)+' '+r.url) if r.status>=500 else None)
 def call(role,method,path,body=None,status=200):
  h={'Authorization':'Bearer '+users[role]['token'],'Idempotency-Key':str(uuid.uuid4())};r=page.request.fetch(BASE+'/api/v1'+path,method=method,data=body,headers=h)
  assert r.status==status,(role,method,path,r.status,r.text());return r.json()
 def attach(role,owner,d,filename):
  buf=io.BytesIO();Image.new('RGB',(60,40),'white').save(buf,format='PNG')
  r=page.request.post(BASE+'/api/v1/files/uploads',headers={'Authorization':'Bearer '+users[role]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'other','operationId':str(uuid.uuid4()),'file':{'name':filename+'.png','mimeType':'image/png','buffer':buf.getvalue()}});assert r.status==201,r.text();f=r.json();call(role,'POST','/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']});return f
 def act(role,path,d,action,note=''):
  now=call(role,'GET',path+'/'+d['id']);return call(role,'POST',path+'/'+d['id']+'/transitions',{'expectedVersion':now['version'],'action':action,'note':note})
 R='/bridge-quality-records';P='/bridge-quality-plans'
 checkpoint=OUT/'flow.json'
 if os.environ.get('BRIDGE_QA_REUSE')=='1':
  saved=json.loads(checkpoint.read_text());spec,pour,cube=saved['plan'],saved['pour'],saved['cube']
 else:
  d=users['qa.sky'];p=d['p'];today=date.fromisoformat(d['today']);cast=str(today-timedelta(days=30))
  # Real authorised drawing review/issue provides the frozen engineering source.
  drawing=call('planner.sky','POST','/project-drawings/'+p+'/drawings',{'number':'DEMO/BQ/'+uid,'title':'Bridge QA verification drawing','discipline':'structural','drawingType':'structural'},201)
  rev=call('planner.sky','POST','/drawings/'+drawing['id']+'/revisions',{'revisionCode':'R0','purpose':'construction','clientApprovalRef':'DEMO/IE/'+uid},201);attach('planner.sky','projects.drawingrevision',rev,'issued-drawing');rev=act('planner.sky','/drawing-revisions',rev,'submit');rev=act('pm.sky','/drawing-revisions',rev,'approve');rev=act('planner.sky','/drawing-revisions',rev,'issue')
  spec=call('qa.sky','POST',P,{'projectId':p,'kind':'concrete','title':'DEMO concrete ITP '+uid,'specification':'Client-approved demonstration acceptance specification','criteria':[{'phase':'pour','key':'slump','label':'Specified slump','unit':'mm','type':'number','minimum':'60','maximum':'100'},{'phase':'cube','key':'strength','label':'Specified sample strength','unit':'MPa','type':'number','minimum':'40'}],'configuration':{'cubeAges':[7,28],'samplesPerAge':2}},201);spec=act('qa.sky',P,spec,'submit');spec=act('qa.lead',P,spec,'approve')
  pour=call('qa.sky','POST',R,{'projectId':p,'kind':'pour','title':'DEMO bridge pour '+uid,'reference':'DEMO/PRE/'+uid,'location':'Demo Pier P3','on':cast,'planId':spec['id'],'drawingId':rev['id'],'data':{'mixDesign':'DEMO/MIX/'+uid,'prechecks':{k:True for k in ['reinforcement','formwork','embedments','access','sampling','mixApproved']},'results':{'slump':'80'}}},201);attach('qa.sky','bridge_quality.qualityrecord',pour,'prepour-photo');pour=act('qa.sky',R,pour,'submit');pour=act('qa.lead',R,pour,'approve')
  # Exercise the actual-pour UI; generated schedules use the approved plan ages/sample counts.
  page.goto(BASE+'/login');page.evaluate("d=>{localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d);page.goto(BASE+'/quality/bridge-records/'+pour['id']);page.get_by_role('button',name='Record actual pour',exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Actual pour date').fill(cast);modal.get_by_label('Actual concrete volume (m³)').fill('12.5');modal.get_by_label('Batch / delivery references').fill('DEMO/BATCH/'+uid);modal.get_by_role('button',name='Confirm',exact=True).click();modal.wait_for(state='hidden');page.get_by_text('Scheduled tests and non-conformance actions',exact=True).wait_for();pour=call('qa.sky','GET',R+'/'+pour['id']);assert len([x for x in pour['followups'] if x['kind']=='cube'])==2
  first=next(x for x in pour['followups'] if x['kind']=='cube');cube=call('qa.sky','GET',R+'/'+first['id']);cube=call('qa.sky','PATCH',R+'/'+cube['id'],{'expectedVersion':cube['version'],'on':str(today),'reference':'DEMO/LAB/'+uid,'data':{'laboratory':'Demo approved laboratory','machineCalibration':'DEMO/CAL/'+uid,'samples':[{'sampleId':'C1','values':{'strength':'45'}},{'sampleId':'C2','values':{'strength':'46'}}]}});attach('qa.sky','bridge_quality.qualityrecord',cube,'cube-lab-certificate');cube=act('qa.sky',R,cube,'submit');cube=act('qa.lead',R,cube,'approve');assert cube['result']=='passed'
  checkpoint.write_text(json.dumps({'plan':spec,'pour':pour,'cube':cube}))
 for role in ['qa.sky','qa.lead','eng.sky','pm.sky','auditor']:
  d=users[role];page.goto(BASE+'/login');page.evaluate("d=>{localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/quality/pour-cards','/quality/cube-tests','/quality/pile-tests','/quality/bearing-inspection','/quality/ncr','/quality/test-plans','/quality/bridge-records/'+pour['id'],'/quality/bridge-records/'+cube['id']]:
    page.goto(BASE+path);page.locator('.full-width').first.wait_for();page.wait_for_timeout(180);assert page.locator('.ant-alert-error').count()==0,(role,width,path,page.locator('.ant-alert-error').all_text_contents());assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+2'),(role,width,path,'horizontal overflow');views+=1
   page.screenshot(path=str(OUT/(role.replace('.','-')+'-'+str(width)+'.png')),full_page=True)
 for typ,record in [('plans',spec),('records',pour),('records',cube)]:
  page.set_viewport_size({'width':1440,'height':1000});page.goto(BASE+'/print/bridge-quality/'+typ+'/'+record['id']);page.locator('.bq-document').wait_for();page.pdf(path=str(OUT/(record['kind']+'.pdf')),format='A4',print_background=True,display_header_footer=True)
 assert page.request.get(BASE+'/api/v1'+R+'/'+pour['id'],headers={'Authorization':'Bearer '+users['pm.met']['token']}).status==404
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'pourId':pour['id'],'cubeId':cube['id'],'planId':spec['id'],'errors':errors,'serverFailures':failures}));b.close()
