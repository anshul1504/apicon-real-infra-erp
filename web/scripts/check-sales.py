"""SL-01–07 live browser journey. JWTs stay in memory; private screenshots/PDF stay in /tmp."""
import io,json,subprocess,uuid
from datetime import date
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-sales');OUT.mkdir(exist_ok=True)
NAMES=['billing.sky','pm.sky','measurement.sky','finance.checker','accounts','auditor','superadmin','pm.met']
code="import json;from iam.models import User;from core.models import Project;from projects.models import ClientAgreement,BillOfQuantities;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');bq=BillOfQuantities.objects.filter(project=p,status='approved',agreement__status='approved').select_related('agreement').first();out={'_ag':[str(bq.agreement_id),bq.agreement.agreement_no]};\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'id':str(u.pk),'name':u.get_full_name() or u.username,'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
AG,AGNO=identities.pop('_ag');U='http://localhost:5173'
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='billing.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,body=None,expected=200,method=None):
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  box=scope.get_by_label(lbl,exact=True).filter(visible=True).last;scope.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click()
  opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for();opt.click();page.wait_for_timeout(200)
 def attach(d,owner,name='demo-proof.png'):
  buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
  r=page.request.post(U+'/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'operationId':str(uuid.uuid4()),'file':{'name':name,'mimeType':'image/png','buffer':buf.getvalue()}})
  assert r.status==201,r.text();f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 def act(label,note=None):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);raise
  page.get_by_role("dialog").wait_for()
  if note:page.get_by_role('dialog').get_by_label('Note / reason').fill(note)
  page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.get_by_role('dialog').wait_for(state='hidden');page.wait_for_timeout(400)
 rid=lambda:page.url.rstrip('/').split('/')[-1]
 saved=lambda base:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))

 # SL-01: order from the approved BOQ (reuse an existing order on reruns).
 login('billing.sky');orders=req('/sales-orders?agreement='+AG)['items'];existing=[o for o in orders if o['status']=='approved'];pending=[o for o in orders if o['status']=='in_review']
 if existing:oid=existing[0]['id']
 elif pending:
  oid=pending[0]['id'];login('pm.sky');page.goto(U+'/sales/orders/'+oid);act('Approve','DEMO order matches signed agreement and BOQ')
 else:
  page.goto(U+'/sales/orders/new');choose('Signed client agreement',AGNO);page.get_by_label('Client GSTIN',exact=True).fill('08AAAAA0000A1Z5');page.get_by_role('button',name='Save draft',exact=True).click();saved('/sales/orders/');oid=rid()
  page.get_by_role('button',name='Submit',exact=True).wait_for();act('Submit')
  login('pm.sky');page.goto(U+'/sales/orders/'+oid);act('Approve','DEMO order matches signed agreement and BOQ')
 assert req('/sales-orders/'+oid)['status']=='approved'
 # Joint measurement (UI) → measurement checker verifies (UI).
 login('billing.sky');page.goto(U+'/sales/measurements/new');choose('Agreement / order',AGNO);choose('Order line / milestone','balance');page.get_by_label('Location / structure',exact=True).fill('DEMO Pier P2 pile cap');page.get_by_label('JMR / IE-AE / MB page reference',exact=True).fill('DEMO-JMR-'+uuid.uuid4().hex[:5])
 page.get_by_role('button',name='Add row').click();page.get_by_label('Description',exact=True).last.fill('DEMO pile cap concrete');page.get_by_label('Length',exact=True).last.fill('1');page.get_by_role('button',name='Save draft',exact=True).click();saved('/sales/measurements/');mid=rid()
 page.get_by_role('button',name='Submit',exact=True).wait_for();act('Submit')
 login('measurement.sky');page.goto(U+'/sales/measurements/'+mid);act('Verify measurement','DEMO joint measurement checked with IE record');assert req('/client-measurements/'+mid)['status']=='approved'
 # SL-02: RA bill (UI) → PM approves → submit to client.
 login('billing.sky');open_bill=[x for x in req('/ra-bills?agreement='+AG)['items'] if x['status'] in ('draft','returned','in_review','approved')]
 for x in open_bill:
  if x['status']=='approved':req('/ra-bills/'+x['id']+'/dispatch',{'expectedVersion':x['version'],'submittedOn':str(date.today()),'recipient':'Executive Engineer','recipientOffice':'DEMO Division','letterRef':'DEMO/'+uuid.uuid4().hex[:5]})
  elif x['status'] in ('draft','returned'):req('/ra-bills/'+x['id']+'/transitions',{'expectedVersion':x['version'],'action':'cancel','note':'DEMO rerun cleanup'})
 page.goto(U+'/sales/running-bills/new');choose('Agreement / approved order',AGNO);page.get_by_role('checkbox',name='Bill '+req('/client-measurements/'+mid)['documentNo']).check()
 page.get_by_role('button',name='Save draft bill',exact=True).click();saved('/sales/running-bills/');bid=rid();page.get_by_role('button',name='Submit',exact=True).wait_for();act('Submit')
 login('pm.sky');page.goto(U+'/sales/running-bills/'+bid);act('Approve','DEMO abstract checked against JMR')
 login('billing.sky');page.goto(U+'/sales/running-bills/'+bid);page.get_by_role('button',name='Submit to client').click();page.get_by_role('dialog').get_by_label('Forwarding letter reference').fill('DEMO/APC/BILL/'+uuid.uuid4().hex[:4]);page.get_by_role('dialog').get_by_role('button',name='Confirm').click();page.get_by_role('dialog').wait_for(state='hidden')
 bill=req('/ra-bills/'+bid);assert bill['status']=='submitted' and bill['submission']['packetHash'] and req('/ra-bills/'+bid+'/packet')['verified']
 page.reload();page.get_by_role('button',name='Record acknowledgement').click();page.get_by_role('dialog').get_by_label('Inward / acknowledgement number').fill('DEMO-INW-'+uuid.uuid4().hex[:4]);page.get_by_role('dialog').get_by_role('button',name='Confirm').click();page.get_by_role('dialog').wait_for(state='hidden')
 # SL-05: partial certificate (UI) → finance confirms.
 page.reload();page.get_by_role('button',name='Record client certificate').click();page.wait_for_url('**/sales/certified/new*')
 page.get_by_label('Client certificate / voucher no.',exact=True).fill('DEMO/EE/'+uuid.uuid4().hex[:5]);page.get_by_label('Certified by (EE / AE / IE)',exact=True).fill('DEMO Executive Engineer')
 line=bill['lines'][0];half=float(line['currentQty'])/2
 page.get_by_label('Certified '+line['code'],exact=True).fill(str(half));page.get_by_label('Withheld reason '+line['code'],exact=True).fill('DEMO cube test results awaited')
 page.get_by_role('button',name='Save draft certificate',exact=True).click();saved('/sales/certified/');cid=rid();c=req('/client-certificates/'+cid);attach(c,'sales.clientcertificate','demo-certificate.png');page.reload();act('Submit')
 login('finance.checker');page.goto(U+'/sales/certified/'+cid);act('Confirm certificate','DEMO certificate verified with division voucher');c=req('/client-certificates/'+cid);assert c['status']=='approved' and c['partial'] and c['withheld'][0]['status']=='open'
 # SL-07: receipt (UI) → finance posts → reconcile.
 login('accounts');page.goto(U+'/sales/collections/new');choose('Agreement',AGNO);ref='DEMO-UTR-'+uuid.uuid4().hex[:8].upper();page.get_by_label('Bank / UTR / PFMS reference',exact=True).fill(ref);page.get_by_label('Amount received (₹)',exact=True).fill(str(float(c['outstanding'])+500));page.get_by_label('Receiving bank account',exact=True).fill('DEMO SBI CC A/c 1234')
 page.get_by_role('button',name='Add allocation').click();choose('Certificate',c['documentNo']);page.get_by_label('Amount (₹)',exact=True).last.fill(c['outstanding']);page.get_by_role('button',name='Save draft receipt',exact=True).click();saved('/sales/collections/');rcid=rid()
 rc=req('/client-receipts/'+rcid);assert rc['onAccount']=='500';attach(rc,'sales.clientreceipt','demo-bank-advice.png');page.reload();act('Submit')
 login('finance.checker');page.goto(U+'/sales/collections/'+rcid);act('Post receipt','DEMO credit seen in bank statement');assert req('/client-receipts/'+rcid)['status']=='posted'
 again=page.request.post(U+'/api/v1/client-receipts/'+rcid+'/transitions',headers={'Authorization':'Bearer '+identities[actor]['token']},data={'expectedVersion':req('/client-receipts/'+rcid)['version'],'action':'approve'});assert again.status==409
 page.reload();page.get_by_role('button',name='Reconcile with bank').click();page.get_by_role('dialog').get_by_label('Statement / entry reference').fill('DEMO stmt p1');page.get_by_role('dialog').get_by_role('button',name='Confirm').click();page.get_by_role('dialog').wait_for(state='hidden')
 assert req('/client-certificates/'+cid)['outstanding']=='0'
 mis=req('/sales-mis?project='+identities['pm.sky']['p']);row=[r for r in mis['rows'] if r['agreementId']==AG][0];assert float(row['collected'])>0 and 'posted receipt' in mis['basis']['collected']
 # Role / responsive sweep.
 views=0;pages=['/sales/orders','/sales/orders/'+oid,'/sales/measurements','/sales/measurements/'+mid,'/sales/running-bills','/sales/running-bills/'+bid,'/sales/abstract','/sales/submitted','/sales/certified','/sales/certified/'+cid,'/sales/collections','/sales/collections/'+rcid,'/sales/mis']
 for name in ['billing.sky','pm.sky','measurement.sky','finance.checker','accounts','auditor','superadmin']:
  login(name)
  for width in [360,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in pages:
    page.goto(U+path);page.wait_for_timeout(300)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    if width==1440 and name in ('billing.sky','finance.checker'):page.screenshot(path=str(OUT/f'{name}-{path.strip("/").replace("/","-")}.png'),full_page=True)
    views+=1
 login('pm.met');assert page.request.get(U+'/api/v1/ra-bills/'+bid,headers={'Authorization':'Bearer '+identities[actor]['token']}).status==404
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000});page.goto(U+'/print/ra-bill/'+bid);page.locator('.po-ttl h1').wait_for();page.wait_for_timeout(400)
 page.pdf(path=str(OUT/'ra-bill.pdf'),format='A4',landscape=True,print_background=True);text=''.join(p.extract_text() for p in PdfReader(OUT/'ra-bill.pdf').pages);flat=text.replace(' ','').replace('\n','')
 assert 'RUNNINGACCOUNTBILL' in flat and 'Netamountreceivable' in flat and 'localhost:' not in text
 for path,title,must in [('/print/sales-order/'+oid,'SALES ORDER','Order value incl. GST'),('/print/measurement/'+mid,'JOINT MEASUREMENT','Total quantity'),('/print/client-certificate/'+cid,'CLIENT BILL CERTIFICATE','Net certified payable'),('/print/money-receipt/'+rcid,'MONEY RECEIPT','Received with thanks')]:
  page.goto(U+path);page.locator('.print-doc .po-ttl h1').wait_for();page.wait_for_timeout(400);f=OUT/(path.split('/')[2]+'.pdf');page.pdf(path=str(f),format='A4',print_background=True)
  t=''.join(p.extract_text() for p in PdfReader(f).pages).replace(' ','').replace('\n','');assert title.replace(' ','') in t and must.replace(' ','') in t and 'localhost:' not in t,(path,t[:300])
 page.goto(U+'/launcher');page.wait_for_timeout(600);page.screenshot(path=str(OUT/'launcher.png'),full_page=True)
 b.close()
assert not errors,errors[:5];assert not failures,failures[:5]
print(json.dumps({'order':oid,'bill':bid,'certificate':cid,'receipt':rcid,'views':views,'pdf':str(OUT/'ra-bill.pdf')}))
