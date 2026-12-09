"""SN-01–03 live browser journey. JWTs stay in memory; private screenshots/PDF stay in /tmp."""
import io,json,re,subprocess,uuid
from datetime import datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-snags');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['eng.sky','qa.sky','pm.sky','qa.lead','auditor','superadmin','pm.met']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'id':str(u.pk),'name':u.get_full_name() or u.username,'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='eng.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,body=None,expected=200):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def choose(label,text):
  box=page.get_by_label(label,exact=True).filter(visible=True).last;page.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click();opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for()
  if opt.get_attribute('aria-selected')!='true':opt.click()
  page.locator('label',has_text=label).filter(visible=True).last.click() if page.locator('.ant-select-dropdown:visible').count() else None;page.wait_for_timeout(200)
 def attach(d,name='demo-snag.png',owner='snags.snag'):
  buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
  r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+identities[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':{'name':name,'mimeType':'image/png','buffer':buf.getvalue()}})
  assert r.status==201,r.text();f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']});return f
 def modal(label):
  try: page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click(timeout=8000)
  except Exception:
   page.screenshot(path=str(OUT/'fail.png'),full_page=True);t=page.get_by_text(label,exact=True);print('DBG',page.url,t.count(),[x.evaluate('e=>e.closest("button")?e.closest("button").outerHTML.slice(0,300):e.parentElement.outerHTML.slice(0,300)') for x in t.all()]);raise
  page.get_by_role('dialog').wait_for()
 def confirm():
  page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.get_by_role('dialog').wait_for(state='hidden');page.wait_for_timeout(250)
 login('eng.sky');page.goto('http://localhost:5173/quality/snags/new');page.get_by_label('Issue summary',exact=True).fill('DEMO snag verification '+uuid.uuid4().hex[:6]);page.get_by_label('Physical location / chainage',exact=True).fill('DEMO Pier P3 north face');choose('Severity','Critical');page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url('**/quality/snags/*');page.get_by_role('button',name='Submit',exact=True).wait_for();sid=page.url.split('/')[-1];d=req('/quality-snags/'+sid)
 failed=page.request.post('http://localhost:5173/api/v1/quality-snags/'+sid+'/transitions',headers={'Authorization':'Bearer '+identities[actor]['token']},data={'action':'submit','expectedVersion':d['version'],'photoIds':[]});assert failed.status==409 and failed.json()['code']=='MISSING_EVIDENCE';assert req('/quality-snags/'+sid)['status']=='draft'
 initial=attach(d);page.reload();modal('Submit');choose('Completed issue photos','demo-snag.png');confirm();assert req('/quality-snags/'+sid)['status']=='open'
 login('pm.sky');page.goto('http://localhost:5173/quality/snags/'+sid);modal('Assign / reschedule');choose('Assignee',identities['qa.sky']['name']+' · QA inspector');choose('Independent verifier',identities['pm.sky']['name']);page.get_by_role('dialog').get_by_label('Assignment / deadline reason').fill('DEMO repair before next work stage');confirm();assert req('/quality-snags/'+sid)['status']=='assigned'
 login('qa.sky');page.goto('http://localhost:5173/quality/snags/'+sid);modal('Acknowledge');confirm();modal('Start');confirm();fix=attach(d,'demo-repair.png');page.reload();modal('Request verification');choose('Completed repair photos','demo-repair.png');page.get_by_role('dialog').get_by_label('Progress / resolution note').fill('DEMO repair completed and photo recorded');confirm();assert req('/quality-snags/'+sid)['status']=='ready_verification'
 assert not page.get_by_role('button',name='Verify & close',exact=True).count()
 login('pm.sky');page.goto('http://localhost:5173/quality/snags/'+sid);modal('Verify & close');page.get_by_role('dialog').get_by_label('Progress / resolution note').fill('DEMO independent inspection confirms satisfactory repair');confirm();assert req('/quality-snags/'+sid)['status']=='closed'
 # A second critical issue exercises separately approved risk acceptance without weakening the verified first ticket.
 login('eng.sky');p=identities[actor]['p'];second=req('/quality-snags',{'projectId':p,'clientDraftId':str(uuid.uuid4()),'summary':'DEMO minor finish accepted by IE '+uuid.uuid4().hex[:6],'location':'DEMO Pier P4 finish','severity':'major','category':'workmanship','blocking':True,'capturedAt':datetime.now(ZoneInfo('Asia/Kolkata')).isoformat()},201);f=attach(second,'demo-waiver-snag.png');req('/quality-snags/'+second['id']+'/transitions',{'expectedVersion':second['version'],'action':'submit','photoIds':[f['id']]});page.goto('http://localhost:5173/quality/snags/'+second['id']);modal('Request waiver');page.get_by_label('Waiver reason',exact=True).fill('DEMO written IE acceptance of finish tolerance');page.get_by_label('Risk controls / authority basis',exact=True).fill('DEMO monitor during next inspection, IE/DEMO/001');confirm();page.wait_for_url('**/quality/snags/waivers/*');wid=page.url.split('/')[-1];v=req('/quality-snag-waivers/'+wid);attach(v,'demo-risk-authority.png','snags.snagwaiver');page.reload();modal('Submit');confirm()
 login('pm.sky');page.goto('http://localhost:5173/quality/snags/waivers/'+wid);modal('Approve');page.get_by_label('Decision / risk acceptance note',exact=True).fill('DEMO IE authority and monitoring controls independently checked');confirm();assert req('/quality-snag-waivers/'+wid)['status']=='approved'
 views=0
 for name in ['eng.sky','qa.sky','pm.sky','qa.lead','auditor','superadmin']:
  login(name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/quality/snags','/quality/snags/'+sid,'/quality/snags/waivers/'+wid]:
    page.goto('http://localhost:5173'+path);page.wait_for_timeout(350)
    assert not page.get_by_text('Not found',exact=True).count(),(name,path)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(name,width,path)
    page.screenshot(path=str(OUT/f'{name}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 login('pm.met');assert page.request.get('http://localhost:5173/api/v1/quality-snags/'+sid,headers={'Authorization':'Bearer '+identities[actor]['token']}).status==404
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000})
 for path,name in [('/print/quality-snag/'+sid,'snag'),('/print/quality-snag-waiver/'+wid,'waiver')]:
  page.goto('http://localhost:5173'+path);page.locator('.po-ttl h1').wait_for();page.wait_for_timeout(350);page.pdf(path=str(OUT/(name+'.pdf')),format='A4',print_background=True,display_header_footer=True)
  text=''.join(p.extract_text() for p in PdfReader(OUT/(name+'.pdf')).pages);assert 'localhost:' not in text and '192.168.' not in text and ('SNG/APC' if name=='snag' else 'QSW/APC') in text
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'snagId':sid,'waiverId':wid,'draftPreserved':True,'formalPdfs':2,'errors':errors,'serverFailures':failures}));b.close()
