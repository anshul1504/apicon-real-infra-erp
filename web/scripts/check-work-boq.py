"""PL-02 and govt SOR/BOQ local journey: retained WBS copy and approved rate history. Artifacts stay in /tmp."""
import json,re,subprocess,time,uuid
from pathlib import Path
from datetime import datetime,timedelta,timezone
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-work-boq');OUT.mkdir(exist_ok=True)
subprocess.run(['docker','compose','exec','-T','backend','python','manage.py','seed_demo','--no-demo-transactions'],cwd=ROOT,check=True,capture_output=True)
script="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['planner.sky','contracts.sky','pm.sky','finance.checker','auditor','mgmt','pm.met']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(20000);errors=[];failures=[];actor='planner.sky'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;d=identities[name];page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
 def req(path,body=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+identities[actor]['token'],**({'Idempotency-Key':str(uuid.uuid4())} if body is not None else {})},data=body)
  j=r.json();assert r.status==expected,(path,r.status,j);return j
 def attach_api(d,owner):
  r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'operationId':str(uuid.uuid4()),'docType':'contract','file':{'name':'signed-demo.png','mimeType':'image/png','buffer':(OUT/'evidence.png').read_bytes()}})
  assert r.status==201,r.json();f=r.json();return req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 def api_transition(endpoint,d,action,**extra):return req(f"/{endpoint}/{d['id']}/transitions",{'expectedVersion':d['version'],'action':action,**extra})
 def choose(label,text):
  page.get_by_role('combobox',name=label).click();page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first.click()
 def work_confirm(label,note=''):
  page.get_by_role('button',name=label,exact=True).click();modal=page.get_by_role('dialog');
  if note:modal.get_by_label('Decision / change reason',exact=True).fill(note)
  modal.get_by_role('button',name='Confirm',exact=True).click();modal.wait_for(state='hidden')
 def rate_confirm(label,note=''):
  page.get_by_role('button',name=label,exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Rate decision / revision reason',exact=True).fill(note);modal.get_by_role('button',name='OK',exact=True).click();modal.wait_for(state='hidden')
 def upload(base):
  page.get_by_role('button',name='Upload').click();page.locator('input[type=file]').set_input_files(str(OUT/'evidence.png'));page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url('**'+base)
 now=datetime.now(timezone(timedelta(hours=5,minutes=30)));today=now.date().isoformat();suffix=str(int(time.time()))+'-'+uuid.uuid4().hex[:4];code='DEMO-WORK-'+suffix
 login('planner.sky');page.goto('http://localhost:5173/projects/works');page.get_by_role('button',name='New category',exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Category code',exact=True).fill('BR-'+suffix);modal.get_by_label('Category name',exact=True).fill('Demo bridge structural works');modal.get_by_role('button',name='Save category',exact=True).click();modal.wait_for(state='hidden')
 page.get_by_role('link',name='New work entry').click();page.get_by_label('Work code',exact=True).fill(code);choose('Work category','BR-'+suffix);choose('Unit of measure','CUM ·');page.get_by_label('Work description / specification',exact=True).fill('Demo cast-in-place bridge concrete')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/works/[0-9a-f-]{36}$'));wid=page.url.split('/')[-1];wbase='/projects/works/'+wid;page.locator('.doc-stats').wait_for();page.screenshot(path=str(OUT/'evidence.png'));work_confirm('Submit for review')
 login('pm.sky');page.goto('http://localhost:5173'+wbase);work_confirm('Approve')
 login('planner.sky');page.goto('http://localhost:5173'+wbase);page.get_by_role('button',name='Copy to project WBS',exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('New project WBS code',exact=True).fill('LIB-'+suffix);modal.get_by_label('Planned work quantity',exact=True).fill('10');modal.get_by_role('button',name='Confirm',exact=True).click();modal.wait_for(state='hidden')
 assert req('/work-catalogue/'+wid)['projectCopies'][0]['snapshot']['description']=='Demo cast-in-place bridge concrete'
 page.goto('http://localhost:5173/projects/rate-schedules/new')
 for label,value in [('SOR edition code','DEMO-SOR-'+suffix),('Issuing department / publisher','Demo PWD Bridge Division'),('Region / rate zone','Demo bridge zone'),('SOR effective from',today),('Publication / corrigendum reference','DEMO-PUB-'+suffix)]:page.get_by_label(label,exact=True).fill(value)
 page.get_by_role('button',name='Add item').click();choose('Approved work definition',code);page.get_by_role('spinbutton',name='Published unit rate',exact=True).fill('49000');page.get_by_label('Rate basis',exact=True).fill('Published INR per cubic metre; tax excluded')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/rate-schedules/[0-9a-f-]{36}$'));sid=page.url.split('/')[-1];sbase='/projects/rate-schedules/'+sid;page.locator('.doc-stats').wait_for();upload(sbase);rate_confirm('Submit for review')
 login('pm.sky');page.goto('http://localhost:5173'+sbase);rate_confirm('Approve')
 # Fresh signed parent contract uses the already-verified tender/LOA APIs; the new BOQ flow below is driven through UI.
 login('planner.sky');page.goto('http://localhost:5173/projects/tenders')
 t=req('/tenders',{'projectId':identities[actor]['p'],'nitNo':'DEMO-BOQ-NIT-'+suffix,'authority':'Demo NHAI Bridge Division','title':'Demo BOQ contract package','publicationDate':today,'submissionDeadline':(now+timedelta(days=3)).isoformat(),'estimatedValue':'500000','bidValue':'490000','completionDays':365},201)
 proof=attach_api(t,'projects.tender');t=api_transition('tenders',t,'submit')
 login('pm.sky');t=api_transition('tenders',t,'approve')
 login('planner.sky');t=api_transition('tenders',t,'record_bid',bidReference='ACK-'+suffix,bidSubmittedAt=datetime.now(timezone.utc).isoformat(),proofFileId=proof['id']);t=api_transition('tenders',t,'won',resultDate=today,note='Demo client award notice checked',proofFileId=proof['id'])
 a=req(f"/tenders/{t['id']}/agreement",{'expectedVersion':t['version'],'loaNo':'LOA-'+suffix,'loaDate':today,'agreementNo':'AG-'+suffix,'agreementDate':today,'contractValue':'490000','commencementDate':today,'completionDate':(now+timedelta(days=365)).date().isoformat()},201)
 attach_api(a,'projects.clientagreement');a=api_transition('client-agreements',a,'submit');login('pm.sky');a=api_transition('client-agreements',a,'approve')
 login('planner.sky');page.goto('http://localhost:5173/projects/boq/new');choose('Approved client agreement',a['agreementNo']);page.get_by_label('BOQ rates effective from',exact=True).fill(today);page.get_by_label('BOQ value basis — tax / allowances / scope',exact=True).fill('Signed civil package before tax and allowances')
 page.get_by_role('button',name='Add item').click();choose('Approved work definition',code);page.get_by_label('Client BOQ description',exact=True).fill('Demo agreed foundation concrete');page.get_by_role('spinbutton',name='Agreed quantity',exact=True).fill('10');choose('SOR rate reference','DEMO-SOR-'+suffix)
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/boq/[0-9a-f-]{36}$'));bid=page.url.split('/')[-1];bbase='/projects/boq/'+bid;page.locator('.doc-stats').wait_for();upload(bbase);rate_confirm('Submit for review')
 login('pm.sky');page.goto('http://localhost:5173'+bbase);rate_confirm('Approve');assert req('/client-boqs/'+bid)['total']=='490000'
 login('planner.sky');page.goto('http://localhost:5173'+sbase);rate_confirm('New revision','Department corrigendum increases the published unit rate');page.wait_for_url(re.compile(r'/projects/rate-schedules/[0-9a-f-]{36}/edit$'));new_sid=page.url.split('/')[-2];page.get_by_role('spinbutton',name='Published unit rate',exact=True).fill('50000');page.get_by_label('Rate basis',exact=True).fill('Revised publication INR per cubic metre; tax excluded');page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url('**/projects/rate-schedules/'+new_sid);page.locator('.doc-stats').wait_for();upload('/projects/rate-schedules/'+new_sid);rate_confirm('Submit for review')
 login('pm.sky');page.goto('http://localhost:5173/projects/rate-schedules/'+new_sid);rate_confirm('Approve')
 frozen=req('/client-boqs/'+bid);assert frozen['total']=='490000' and frozen['lines'][0]['rate']=='49000' and frozen['lines'][0]['snapshot']['sor']['rate']=='49000'
 login('planner.sky');page.goto('http://localhost:5173'+wbase);work_confirm('Archive','Retired library standard; preserve existing project references');w=req('/work-catalogue/'+wid);assert w['status']=='archived' and len(w['projectCopies'])==1
 assert req('/client-boqs/'+bid)['lines'][0]['snapshot']['work']['code']==code
 views=0
 for name in ['planner.sky','contracts.sky','pm.sky','finance.checker','auditor','mgmt']:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for kind,path in [('library','/projects/works'),('work',wbase),('sor-register','/projects/rate-schedules'),('sor',sbase),('boq-register','/projects/boq'),('boq',bbase)]:
    page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(180)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(name,width,path)
    if kind=='work':assert code in page.title()
    if kind=='boq':assert 'BOQ/APC/' in page.title()
    if kind=='sor':assert 'SOR/APC/' in page.title()
    page.screenshot(path=str(OUT/f'{name}-{kind}-{width}.png'),full_page=True);views+=1
 login('pm.met');page.goto('http://localhost:5173/projects/works');assert req('/work-catalogue/'+wid)['projectCopies']==[];req('/client-boqs/'+bid,expected=404)
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'responsiveViews':views,'roles':6,'workId':wid,'sorId':sid,'sorRevisionId':new_sid,'boqId':bid,'frozenBoqRate':'49000','frozenBoqTotal':'490000','pageErrors':errors,'serverErrors':failures}));b.close()
