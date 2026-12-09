"""WK07–10 local report journey, source masking, revision and professional PDF. Artifacts remain in /tmp."""
import json,subprocess,uuid
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-contract-reports');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['contracts.sky','finance.checker','auditor','pm.sky','eng.sky','pm.met','superadmin']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='contracts.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",identities[name])
 def req(path,body=None,expected=200,method=None):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers={'Authorization':'Bearer '+identities[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 login('contracts.sky');p=identities[actor]['p'];today=datetime.now(ZoneInfo('Asia/Kolkata')).date();name='DEMO expected receipt '+uuid.uuid4().hex[:6]
 before=req(f'/projects/{p}/contracts-reports/cash-flow');actual_before=before['totals']['actualIn']
 page.goto('http://localhost:5173/contracts/cash-flow');page.get_by_role('button',name='Expected cash').click();modal=page.get_by_role('dialog');modal.get_by_label('Receipt / disbursement description').fill(name);modal.get_by_label('Expected amount (INR)').fill('1234.50');modal.get_by_label('Likely cash date').fill(str(today));modal.get_by_label('Assumption / revision reason').fill('DEMO client indication only; no bank-cleared receipt');modal.get_by_role('button',name='Save',exact=True).click();page.wait_for_timeout(600)
 choices=req(f'/projects/{p}/contracts-reports/cash-flow/choices');e=next(x for x in choices['expectations'] if x['description']==name)
 req(f'/projects/{p}/cash-expectations/{e["id"]}',{'expectedVersion':e['version'],'amount':'1234.50','expectedDate':str(today+timedelta(days=5)),'note':'DEMO client deferred expected receipt'},method='PATCH')
 after=req(f'/projects/{p}/contracts-reports/cash-flow');assert after['totals']['actualIn']==actual_before
 page.reload();page.get_by_role('button',name='Publish snapshot').click();modal=page.get_by_role('dialog');snapshot_name='DEMO cash forecast '+uuid.uuid4().hex[:6];modal.get_by_label('Snapshot name').fill(snapshot_name);modal.get_by_label('Basis / assumptions').fill('DEMO expected receipts and AP dates; actual cleared cash unchanged');modal.get_by_role('button',name='Save',exact=True).click();page.wait_for_timeout(500)
 snaps=req(f'/projects/{p}/contracts-reports/cash-flow/snapshots');snapshot=next(x for x in snaps['items'] if x['name']==snapshot_name)
 views=0
 for actor_name in ['contracts.sky','finance.checker','auditor','superadmin']:
  login(actor_name)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for kind in ['cash-flow','cost-to-complete','schedule-vs-actual','mis']:
    page.goto('http://localhost:5173/contracts/'+kind);page.get_by_role('heading',name={'cash-flow':'Project cash flow','cost-to-complete':'Cost to complete','schedule-vs-actual':'Schedule vs actual','mis':'Contracts MIS'}[kind],exact=True).wait_for();page.wait_for_timeout(350)
    assert not page.get_by_text('Not found',exact=True).count(),(actor_name,kind)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(actor_name,width,kind)
    page.screenshot(path=str(OUT/f'{actor_name}-{width}-{kind}.png'),full_page=True);views+=1
 for actor_name in ['pm.sky','eng.sky']:
  login(actor_name)
  for kind in ['schedule-vs-actual','mis']:
   page.goto('http://localhost:5173/contracts/'+kind);page.wait_for_timeout(500)
   if kind=='mis':assert req(f'/projects/{p}/contracts-reports/mis')['financeVisible'] is False
 login('pm.met');req(f'/projects/{p}/contracts-reports/mis',expected=404)
 login('superadmin');page.set_viewport_size({'width':1440,'height':1000})
 for kind in ['cash-flow','cost-to-complete','schedule-vs-actual','mis']:
  page.goto(f'http://localhost:5173/print/contracts-report/{kind}/{p}');page.locator('.po-doc').wait_for();page.wait_for_timeout(300);path=OUT/f'{kind}.pdf';page.pdf(path=str(path),format='A4',print_background=True,display_header_footer=True);pdf=PdfReader(path);text=''.join(p.extract_text() for p in pdf.pages);assert 'Apicon' in text and 'localhost:' not in text
 page.goto('http://localhost:5173/print/contracts-report-snapshot/'+snapshot['id']);page.locator('.po-doc').wait_for();page.pdf(path=str(OUT/'frozen-cash-snapshot.pdf'),format='A4',print_background=True,display_header_footer=True)
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'views':views,'snapshotId':snapshot['id'],'actualClearedUnchanged':actual_before,'errors':errors,'serverFailures':failures}))
 b.close()
