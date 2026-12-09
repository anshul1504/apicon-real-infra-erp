"""Vendor qualification / assessment / debarment role journeys; synthetic records and private artifacts stay in /tmp."""
import io,json,subprocess,uuid
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-vendor-governance');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['vendor.admin','proc.approver','buyer','qa.lead','finance.checker','mgmt','auditor','superadmin']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 browser=pw.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);errors=[];fails=[];actor='vendor.admin'
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:fails.append((r.status,r.url)) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,status=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==status,(path,r.status,r.text()[:1200]);return r.json()
 def attach(d,owner):
  b=io.BytesIO();Image.new('RGB',(80,80),'white').save(b,format='PNG')
  r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+ids[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'other','operationId':str(uuid.uuid4()),'file':{'name':'demo-authority.png','mimeType':'image/png','buffer':b.getvalue()}})
  assert r.status==201,r.text();f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 def click_transition(label):
  page.get_by_role('button',name=label,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(400)
 def approve(path,base,d,checker='proc.approver',maker='vendor.admin',owner=None):
  login(maker)
  if owner:attach(d,owner)
  page.goto('http://localhost:5173'+base+'/'+d['id']);page.get_by_role('button',name='Submit',exact=True).wait_for();click_transition('Submit')
  login(checker);page.goto('http://localhost:5173'+base+'/'+d['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();click_transition('Approve');out=req(path+'/'+d['id']);assert out['status']=='approved',out;return out
 login(actor);today=datetime.now(ZoneInfo('Asia/Kolkata')).date();entity=ids[actor]['e'];project=ids[actor]['p'];choices=req('/vendor-documents/choices?entity='+entity);vendor=next(v for v in choices['vendors'] if v['name']=='Western Crane & Launcher Hire');suffix=uuid.uuid4().hex[:8]
 current=next((d for d in req('/vendor-documents?entity='+entity+'&vendor='+vendor['id'])['items'] if d['documentType']=='quality' and d['status']=='approved'),None)
 body={'vendorId':vendor['id'],'documentType':'quality','reference':'DEMO/QMS/'+suffix,'validFrom':str(today),'expiresOn':str(today+timedelta(days=365))}
 if current:body.update(supersedesId=current['id'],revisionReason='DEMO renewed qualification')
 doc=req('/vendor-documents',body,201);doc=approve('/vendor-documents','/vendors/documents',doc,owner='vendors.vendorcompliancedocument')
 login('vendor.admin');renewal=req('/vendor-documents',{**body,'reference':'DEMO/QMS/RENEW/'+suffix,'supersedesId':doc['id'],'revisionReason':'DEMO insurer / certification body renewal','expiresOn':str(today+timedelta(days=730))},201);renewal=approve('/vendor-documents','/vendors/documents',renewal,owner='vendors.vendorcompliancedocument');assert req('/vendor-documents/'+doc['id'])['status']=='superseded'
 login('vendor.admin');template=req('/vendor-assessment-templates',{'entityId':entity,'title':'DEMO response scorecard '+suffix,'reassessAfterDays':90,'criteria':[{'key':'response','label':'Response / site coordination','basis':'manual','weight':'100'}]},201);template=approve('/vendor-assessment-templates','/vendors/assessment/templates',template,checker='qa.lead')
 login('buyer');assessment=req('/vendor-assessments',{'projectId':project,'vendorId':vendor['id'],'templateId':template['id'],'periodFrom':str(today-timedelta(days=30)),'periodTo':str(today),'scores':[{'key':'response','score':'88','comment':'DEMO site response log reviewed'}],'comments':'DEMO reassess in 90 days'},201);assessment=approve('/vendor-assessments','/vendors/assessment',assessment,checker='qa.lead',maker='buyer');assert assessment['weightedScore']=='88'
 login('vendor.admin');debar=req('/vendor-debarments',{'vendorId':vendor['id'],'authority':'DEMO authority only','reference':'DEMO/DB/'+suffix,'reason':'Synthetic restriction / revocation flow verification','startsOn':str(today),'endsOn':str(today)},201);debar=approve('/vendor-debarments','/vendors/debarment',debar,owner='vendors.vendordebarment');assert req('/vendor-documents/choices?entity='+entity)['vendors']
 login('vendor.admin');rev=req('/vendor-debarment-revocations',{'debarmentId':debar['id'],'reference':'DEMO/REV/'+suffix,'reason':'Synthetic authority rescission; restore previous eligibility'},201);rev=approve('/vendor-debarment-revocations','/vendors/debarment/revocations',rev,owner='vendors.vendordebarmentrevocation');assert req('/vendor-debarments/'+debar['id'])['revokedAt']
 views=0
 routes=['/vendors/history','/vendors/analysis','/vendors/documents','/vendors/assessment','/vendors/debarment','/vendors/documents/'+renewal['id'],'/vendors/assessment/'+assessment['id']]
 for name in ids:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in routes:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(300)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000})
 for kind,d in [('documents',renewal),('assessments',assessment),('debarments',debar)]:
  page.goto(f'http://localhost:5173/print/vendor-governance/{kind}/{d["id"]}');page.get_by_text(d['documentNo'],exact=True).wait_for();file=OUT/f'{kind}.pdf';page.pdf(path=str(file),format='A4',print_background=True,display_header_footer=True);pdf=PdfReader(file);txt=''.join(p.extract_text() for p in pdf.pages);assert d['documentNo'] in txt and 'Apicon' in txt and 'localhost:' not in txt
 assert not errors,errors;assert not fails,fails
 print(json.dumps({'views':views,'documentId':renewal['id'],'assessmentId':assessment['id'],'debarmentId':debar['id'],'errors':errors,'serverFailures':fails}));browser.close()
