"""WK-01 local role journey and responsive/PDF checks. Uses synthetic demo data; credentials remain in memory."""
import json,subprocess,uuid
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]; OUT=Path('/tmp/bridgelink-wk01'); OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['planner.sky','superadmin','contracts.sky','pm.sky','finance.checker','eng.sky','pm.met','auditor']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});errors=[];fails=[];actor='contracts.sky'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:fails.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,data=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if data is not None else 'GET',headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=data)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 login(actor);c=req('/work-orders/choices?project='+ids[actor]['p'])
 if not c['wbs']:
  login('planner.sky');req('/project-wbs/'+ids[actor]['p']+'/publish',{'note':'Publish synthetic demo WBS for contractor flow verification'});login('contracts.sky');c=req('/work-orders/choices?project='+ids[actor]['p'])
 assert c['wbs'],c
 today=datetime.now(ZoneInfo("Asia/Kolkata")).date();v=c['contractors'][0]
 d=req('/work-orders',{'projectId':ids[actor]['p'],'vendorId':v['id'],'title':'DEMO browser verification '+uuid.uuid4().hex[:6],'startDate':str(today),'endDate':str(today+timedelta(days=60)),'lines':[{'wbsId':c['wbs'][0]['id'],'description':'Pile reinforcement installation','uom':'MT','qty':'10','rate':'25000'}]},201)
 base='/contracts/work-orders/'+d['id']
 def confirm(action):
  page.get_by_role('button',name=action,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(700)
 page.goto('http://localhost:5173'+base);page.get_by_role('button',name='Submit',exact=True).wait_for();confirm('Submit')
 login('pm.sky');page.goto('http://localhost:5173'+base);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve')
 login('finance.checker');page.goto('http://localhost:5173'+base);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve')
 login('contracts.sky');page.goto('http://localhost:5173'+base);page.get_by_role('tab',name='Documents & approvals').click();page.get_by_role('button',name='Upload',exact=False).first.click();page.wait_for_timeout(500)
 # Verify attachment subroute keeps the document pane visible.
 assert page.get_by_role('tab',name='Documents & approvals').get_attribute('aria-selected')=='true'
 from PIL import Image
 Image.new('RGB',(80,80),'white').save(OUT/'signed.png')
 page.screenshot(path=str(OUT/'signed-copy-upload.png'),full_page=True)
 up=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+ids[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':'contracts.workorder','ownerId':d['id'],'operationId':str(uuid.uuid4()),'docType':'signed_copy','file':{'name':'signed-demo.png','mimeType':'image/png','buffer':(OUT/'signed.png').read_bytes()}})
 assert up.status==201,up.text();f=up.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 page.goto('http://localhost:5173'+base)
 page.get_by_role('button',name='Release',exact=True).click();page.get_by_label('Signed acceptance reference').fill('DEMO/ACCEPTED/001');page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(700)
 d=req('/work-orders/'+d['id']);assert d['status']=='released',d
 views=0
 for name in ['planner.sky','superadmin','contracts.sky','pm.sky','finance.checker','eng.sky','auditor']:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/contracts/work-orders',base]:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(500)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000});page.goto('http://localhost:5173/contracts/work-orders');page.wait_for_timeout(700)
 widths=page.evaluate('({content:document.querySelector("main.content").getBoundingClientRect().width, workspace:document.querySelector("main.content>.ant-space").getBoundingClientRect().width})');assert widths['content']-widths['workspace']<60,widths
 page.goto('http://localhost:5173/print/work-order/'+d['id']);page.get_by_text('WORK ORDER',exact=True).wait_for();page.pdf(path=str(OUT/'work-order.pdf'),format='A4',print_background=True,display_header_footer=True)
 # Presentation-only long-document fixture; no signed server record is changed.
 long_doc={**d,'title':'Long scope print verification','lines':[{**d['lines'][0],'id':str(i),'lineNo':i,'description':f"Scope item {i} · pile / pier construction"} for i in range(1,47)]}
 page.route('**/api/v1/work-orders/'+d['id'],lambda route:route.fulfill(json=long_doc))
 page.reload();page.get_by_text('Scope item 46',exact=False).wait_for();page.pdf(path=str(OUT/'work-order-long.pdf'),format='A4',print_background=True,display_header_footer=True)
 from pypdf import PdfReader
 short=PdfReader(OUT/'work-order.pdf');long=PdfReader(OUT/'work-order-long.pdf')
 assert len(short.pages)==1 and len(long.pages)>1
 assert 'DEMO/ACCEPTED/001' in long.pages[-1].extract_text()
 assert all('localhost:' not in p.extract_text() for p in [*short.pages,*long.pages])
 assert not errors,errors;assert not fails,fails
 print(json.dumps({'views':views,'documentId':d['id'],'widths':widths,'errors':errors,'serverFailures':fails}))
 b.close()
