"""WK-04 synthetic WO → verified MB → approved snag waiver → final certificate. Private artifacts stay in /tmp."""
import io,json,subprocess,uuid
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-completion');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['contracts.sky','eng.sky','measurement.sky','pm.sky','finance.checker','auditor','superadmin']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);errors=[];failures=[];actor='contracts.sky'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,body=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def transition(endpoint,d,action,**extra):
  current=req(f'/{endpoint}/{d["id"]}');return req(f'/{endpoint}/{d["id"]}/transitions',{'expectedVersion':current['version'],'action':action,**extra})
 def attach(d,owner,kind):
  buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
  r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':kind,'operationId':str(uuid.uuid4()),'file':{'name':'demo-certification.png','mimeType':'image/png','buffer':buf.getvalue()}})
  assert r.status==201,r.text();f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 def choose(label,contains):
  box=page.get_by_role('combobox',name=label);page.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click();page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=contains).first.click()
 def confirm(label):
  page.get_by_role('button',name=label,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(500)
 login('contracts.sky');p=identities[actor]['p'];c=req('/work-orders/choices?project='+p);today=datetime.now(ZoneInfo('Asia/Kolkata')).date();v=c['contractors'][0]
 wo=req('/work-orders',{'projectId':p,'vendorId':v['id'],'title':'DEMO final completion '+uuid.uuid4().hex[:6],'startDate':str(today),'endDate':str(today+timedelta(days=30)),'lines':[{'wbsId':c['wbs'][0]['id'],'description':'DEMO certified pile installation','uom':'LS','qty':'1','rate':'1000'}]},201)
 transition('work-orders',wo,'submit');login('pm.sky');transition('work-orders',wo,'approve');login('finance.checker');transition('work-orders',wo,'approve');login('contracts.sky');attach(wo,'contracts.workorder','signed_copy');wo=transition('work-orders',wo,'release',signedRef='DEMO/WCC/SIGNED')
 login('eng.sky');mb=req('/measurements',{'woId':wo['id'],'lineId':wo['lines'][0]['id'],'measuredOn':str(today),'location':'DEMO completed pile','rows':[{'formula':'direct','description':'Joint inspection measured complete scope','qty':'1'}]},201);attach(mb,'contracts.measurement','photo');transition('measurements',mb,'submit');login('measurement.sky');transition('measurements',mb,'approve')
 login('eng.sky');snag=req('/work-snags',{'woId':wo['id'],'description':'DEMO accepted finish deviation '+uuid.uuid4().hex[:6],'blocking':True},201);waiver=req('/snag-waivers',{'snagId':snag['id'],'reason':'DEMO IE accepted the minor finish deviation, reference IE/DEMO/001'},201)
 page.goto('http://localhost:5173/contracts/completion/waivers/'+waiver['id']);choose('Decision','Submit');page.get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(500)
 login('pm.sky');page.goto('http://localhost:5173/contracts/completion/waivers/'+waiver['id']);choose('Decision','Approve');page.get_by_label('Approval / override reason').fill('DEMO IE acceptance verified; waiver approved independently');page.get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(500);assert req('/snag-waivers/'+waiver['id'])['status']=='approved'
 login('eng.sky');page.goto('http://localhost:5173/contracts/completion/new');choose('Released work order',wo['documentNo']);choose('Certificate type','Final completion');page.get_by_label('Passed / verified').check();page.get_by_label('Evidence / IE / inspection reference').fill('DEMO/IE/FINAL/001');page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url('**/contracts/completion/*');page.get_by_role('button',name='Submit',exact=True).wait_for();cid=page.url.split('/')[-1];confirm('Submit')
 login('pm.sky');page.goto('http://localhost:5173/contracts/completion/'+cid);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve');doc=req('/completion-certificates/'+cid);assert doc['status']=='approved' and doc['completionPct']=='100' and doc['snags'][0]['status']=='waived'
 views=0
 for name in identities:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/contracts/completion','/contracts/completion/'+cid,'/contracts/completion/waivers/'+waiver['id']]:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(350)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000});page.goto('http://localhost:5173/print/completion/'+cid);page.get_by_text(doc['documentNo'],exact=True).wait_for();page.pdf(path=str(OUT/'completion-certificate.pdf'),format='A4',print_background=True,display_header_footer=True);pdf=PdfReader(OUT/'completion-certificate.pdf');text=''.join(p.extract_text() for p in pdf.pages);assert doc['documentNo'] in text and doc['signedBy'] in text and 'localhost:' not in text and 'IE/DEMO/001' in text
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'certificateId':cid,'workOrderId':wo['id'],'pdfPages':len(pdf.pages),'errors':errors,'serverFailures':failures}))
 b.close()
