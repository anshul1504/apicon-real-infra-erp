"""WK-02/03 local role journey. Synthetic records and PDF/screenshots remain in /tmp; tokens stay in memory."""
import io,json,subprocess,uuid
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-contract-execution');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['superadmin','labour.sky','eng.sky','measurement.sky','pm.sky','finance.checker','auditor']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(20000);errors=[];failures=[];actor='labour.sky'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,body=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def confirm(label):
  page.get_by_role('button',name=label,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(500)
 login('labour.sky');p=identities[actor]['p'];wo=next(x for x in req('/work-orders?project='+p)['items'] if x['status']=='released' and x.get('executionOpen',True));wo=req('/work-orders/'+wo['id']);today=datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat();shift='general'
 reports=req('/labour-reports?project='+p)['items'];dlr=next((x for x in reports if x['date']==today and x['shift']==shift and x['vendorId']==wo['vendorId'] and x['status']=='approved'),None)
 if not dlr:
  worker=req('/contract-workers',{'projectId':p,'vendorId':wo['vendorId'],'name':'DEMO fitter '+uuid.uuid4().hex[:6],'trade':'fitter','card':'DEMO-'+uuid.uuid4().hex[:10]},201)
  a=req('/worker-attendance',{'workerId':worker['id'],'date':today,'shift':shift,'hours':'8'},201)
  login('pm.sky');page.goto('http://localhost:5173/contracts/labour-report/attendance');page.get_by_role('row').filter(has_text=worker['name']).get_by_role('button',name='Approve attendance').click();page.wait_for_timeout(600)
  login('labour.sky');pre=req(f'/labour-reports/choices?project={p}&wo={wo["id"]}&date={today}&shift={shift}')
  dlr=req('/labour-reports',{'woId':wo['id'],'date':today,'shift':shift,'workArea':'DEMO joint deployment check','lines':pre['prefill']},201)
  page.goto('http://localhost:5173/contracts/labour-report/'+dlr['id']);page.get_by_role('button',name='Submit',exact=True).wait_for();confirm('Submit')
  login('pm.sky');page.goto('http://localhost:5173/contracts/labour-report/'+dlr['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve')
  dlr=req('/labour-reports/'+dlr['id']);assert dlr['status']=='approved'
 login('eng.sky');mb=req('/measurements',{'woId':wo['id'],'lineId':wo['lines'][0]['id'],'measuredOn':today,'location':'DEMO pile installation check','rows':[{'formula':'direct','description':'Joint measured small installation quantity','qty':'0.001'}]},201)
 buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
 up=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':mb['entityId'],'ownerType':'contracts.measurement','ownerId':mb['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':{'name':'joint-measurement.png','mimeType':'image/png','buffer':buf.getvalue()}})
 assert up.status==201,up.text();f=up.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 page.goto('http://localhost:5173/contracts/measurements/'+mb['id']);page.get_by_role('button',name='Submit',exact=True).wait_for();confirm('Submit')
 login('measurement.sky');page.goto('http://localhost:5173/contracts/measurements/'+mb['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve');mb=req('/measurements/'+mb['id']);assert mb['status']=='approved'
 views=0
 for name in identities:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/contracts/labour-report','/contracts/labour-report/'+dlr['id'],'/contracts/measurements','/contracts/measurements/'+mb['id']]:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(350)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000})
 for kind,doc in [('labour',dlr),('measurement',mb)]:
  page.goto(f'http://localhost:5173/print/contract-execution/{kind}/{doc["id"]}');page.get_by_text(doc['documentNo'],exact=True).first.wait_for();page.wait_for_timeout(500);path=OUT/f'{kind}.pdf';page.pdf(path=str(path),format='A4',print_background=True,display_header_footer=True)
  pdf=PdfReader(path);text=''.join(p.extract_text() for p in pdf.pages);assert doc['documentNo'] in text and 'Apicon' in text and 'localhost:' not in text
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'deploymentId':dlr['id'],'measurementId':mb['id'],'errors':errors,'serverFailures':failures}))
 b.close()
