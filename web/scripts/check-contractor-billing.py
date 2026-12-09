"""WK-06 local role journey: signed MB → engineer/finance AP → independent cleared settlement.

Only synthetic data is created. Tokens remain in process memory; private screenshots/PDFs stay under /tmp.
"""
import io,json,subprocess,uuid
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-contractor-billing');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['accounts','contracts.sky','eng.sky','measurement.sky','billing.sky','pm.sky','finance.checker','auditor','superadmin']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 browser=pw.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);errors=[];failures=[];actor='contracts.sky'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,data=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if data is not None else 'GET',headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=data)
  assert r.status==expected,(path,r.status,r.text()[:1200]);return r.json()
 def transition(endpoint,d,action,note=''):
  current=req('/'+endpoint+'/'+d['id']);return req('/'+endpoint+'/'+d['id']+'/transitions',{'expectedVersion':current['version'],'action':action,'note':note})
 def attach(d,owner,kind):
  buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
  r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':kind,'operationId':str(uuid.uuid4()),'file':{'name':'demo-certified-invoice.png','mimeType':'image/png','buffer':buf.getvalue()}})
  assert r.status==201,r.text();f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 def choose(label,text):
  box=page.get_by_role('combobox',name=label);page.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click();page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first.click()
 def confirm(label):
  page.get_by_role('button',name=label,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(650)
 login('contracts.sky');p=identities[actor]['p'];choices=req('/work-orders/choices?project='+p);today=datetime.now(ZoneInfo('Asia/Kolkata')).date();vendor=choices['contractors'][0]
 wo=req('/work-orders',{'projectId':p,'vendorId':vendor['id'],'title':'DEMO contractor billing '+uuid.uuid4().hex[:6],'startDate':str(today),'endDate':str(today+timedelta(days=30)),'retentionPct':'5','gstPct':'18','tdsPct':'2','lines':[{'wbsId':choices['wbs'][0]['id'],'description':'DEMO signed installation work','uom':'LS','qty':'10','rate':'1000'}]},201)
 transition('work-orders',wo,'submit');login('pm.sky');transition('work-orders',wo,'approve');login('finance.checker');transition('work-orders',wo,'approve');login('contracts.sky');attach(wo,'contracts.workorder','signed_copy');wo=req('/work-orders/'+wo['id']);wo=req('/work-orders/'+wo['id']+'/transitions',{'expectedVersion':wo['version'],'action':'release','signedRef':'DEMO/WO/BILLING/ACCEPTED'})
 login('eng.sky');mb=req('/measurements',{'woId':wo['id'],'lineId':wo['lines'][0]['id'],'measuredOn':str(today),'location':'DEMO installed work','rows':[{'formula':'direct','description':'Joint verified installation','qty':'10'}]},201);attach(mb,'contracts.measurement','photo');transition('measurements',mb,'submit');login('measurement.sky');transition('measurements',mb,'approve')
 login('accounts');page.goto('http://localhost:5173/contracts/invoices/new');choose('Released work order',wo['documentNo']);page.get_by_label('Contractor invoice number',exact=True).fill('DEMO/INV/'+uuid.uuid4().hex[:8]);choose('Verified MB 1',mb['documentNo']);page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url('**/contracts/invoices/*');page.get_by_role('button',name='Submit',exact=True).wait_for();bid=page.url.split('/')[-1];bill=req('/contractor-bills/'+bid);attach(bill,'contracts.contractorbill','invoice');page.reload();confirm('Submit')
 login('billing.sky');page.goto('http://localhost:5173/contracts/invoices/'+bid);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve')
 login('finance.checker');page.goto('http://localhost:5173/contracts/invoices/'+bid);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve');bill=req('/contractor-bills/'+bid);assert bill['status']=='posted' and bill['netPayable']=='11100' and bill['apEvents'][0]['debitTotal']==bill['apEvents'][0]['creditTotal']
 login('accounts');settlement=req('/contractor-settlements',{'woId':wo['id'],'billId':bid,'kind':'payment','amount':'11100','on':str(today),'reference':'DEMO/BANK/'+uuid.uuid4().hex[:10]},201);attach(settlement,'contracts.contractorsettlement','other');page.goto('http://localhost:5173/contracts/invoices/settlements/'+settlement['id']);page.get_by_role('button',name='Submit',exact=True).wait_for();confirm('Submit')
 login('finance.checker');page.goto('http://localhost:5173/contracts/invoices/settlements/'+settlement['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();confirm('Approve');assert req('/contractor-settlements/'+settlement['id'])['status']=='posted';assert req('/contractor-bills/'+bid)['status']=='paid'
 views=0
 for name in ['accounts','billing.sky','finance.checker','eng.sky','pm.sky','auditor','superadmin']:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/contracts/invoices','/contracts/invoices/'+bid]:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(400)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
  data=req('/contractor-bills/'+bid)
  if name in ['eng.sky','pm.sky']:assert 'netPayable' not in data and 'rate' not in data['allocations'][0]
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000});page.goto('http://localhost:5173/print/contractor-bill/'+bid);page.get_by_text(bill['documentNo'],exact=True).first.wait_for();page.wait_for_timeout(300);page.pdf(path=str(OUT/'contractor-bill.pdf'),format='A4',print_background=True,display_header_footer=True);pdf=PdfReader(OUT/'contractor-bill.pdf');text=''.join(p.extract_text() for p in pdf.pages);assert bill['documentNo'] in text and 'Apicon' in text and 'localhost:' not in text
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'workOrderId':wo['id'],'billId':bid,'settlementId':settlement['id'],'pdfPages':len(pdf.pages),'errors':errors,'serverFailures':failures}));browser.close()
