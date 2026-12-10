"""AS-01–06 live browser journey. JWTs stay in memory; private screenshots/PDF stay in /tmp."""
import json,subprocess,uuid
from datetime import date,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-assets');OUT.mkdir(exist_ok=True)
NAMES=['asset.sky','finance.checker','pm.sky','maint.checker','accounts','labour.sky']
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
U='http://localhost:5173';TAG='DEMO-TS-'+uuid.uuid4().hex[:4].upper();TODAY=str(date.today())
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='asset.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200,method=None):
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def shot():page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);print('ALERTS',page.locator('.ant-alert, .ant-form-item-explain').all_inner_texts())
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  box=scope.get_by_label(lbl,exact=True).filter(visible=True).last
  try:scope.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click()
  except Exception:shot();raise
  opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for();opt.click();page.wait_for_timeout(200)
 def act(label,note=None):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
  page.get_by_role("dialog").wait_for()
  if note:page.get_by_role('dialog').get_by_label('Note / reason').fill(note)
  page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.get_by_role('dialog').wait_for(state='hidden');page.wait_for_timeout(600)
 def button(label):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
 def ok(name):
  page.get_by_role('dialog').get_by_role('button',name=name,exact=True).click()
  try:page.get_by_role('dialog').wait_for(state='hidden')
  except Exception:shot();raise
  page.wait_for_timeout(600)
 rid=lambda:page.url.rstrip('/').split('/')[-1].split('?')[0]
 def saved(base):
  try:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))
  except Exception:shot();raise
 def fill(lbl,v,dialog=False):
  try:(page.get_by_role('dialog') if dialog else page).get_by_label(lbl,exact=True).filter(visible=True).last.fill(v)
  except Exception:shot();raise
 def save(btn='Save draft'):
  try:page.get_by_role('button',name=btn,exact=True).click()
  except Exception:shot();raise

 # AS-01 register (UI) → finance verifies (UI) → calibration + commission (UI).
 login('asset.sky');page.goto(U+'/assets/register/new');fill('Asset tag',TAG);fill('Asset name','DEMO Leica TS07 total station');fill('Make','Leica');fill('Serial / chassis no.','SN'+TAG)
 fill('Capitalised cost (₹)','450000');fill('Invoice no.','DEMO-INV-'+TAG);page.wait_for_timeout(600);save();saved('/assets/register/');aid=rid()
 a=req('/assets/'+aid);assert a['lifeMonths']==120 and a['calibrationRequired'] and a['residualValue']=='22500.00',a
 page.locator('button:visible').filter(has_text='Submit').first.wait_for();act('Submit')
 login('finance.checker');page.goto(U+'/assets/register/'+aid);act('Approve','DEMO cost matches invoice and GRN');assert req('/assets/'+aid)['status']=='approved'
 login('asset.sky');page.goto(U+'/assets/register/'+aid);button('Commission');page.get_by_role('dialog').get_by_text('Record the calibration certificate first').wait_for();page.get_by_role('dialog').get_by_role('button',name='Cancel').click()
 button('Maintain details');page.get_by_role('dialog').wait_for();fill('Calibration certificate','NABL/CAL/'+TAG,True);fill('Calibration valid to',str(date.today()+timedelta(days=300)),True);fill('Reason for change','DEMO calibration certificate received',True);ok('Save')
 button('Commission');fill('Commissioning note','DEMO installed at S1 survey store',True);ok('Commission')
 a=req('/assets/'+aid);assert a['status']=='active' and a['availability']=='available',a
 # AS-02 issue (UI) → PM approves → handover with signature.
 button('Issue');page.wait_for_url('**/assets/issue/new**');page.wait_for_timeout(600);choose('Employee','Amit');fill('Due return',str(date.today()+timedelta(days=7)));fill('Accessories handed over','Tripod, prism, 2 batteries');save();saved('/assets/issue/');iid=rid()
 act('Submit (reserve)');assert req('/assets/'+aid)['availability']=='reserved'
 login('pm.sky');page.goto(U+'/assets/issue/'+iid);act('Approve custody','DEMO needed for P3 layout')
 login('asset.sky');page.goto(U+'/assets/issue/'+iid);button('Handover');fill('Signed for by (recipient name)','Amit Patil',True);ok('Record')
 assert req('/asset-issues/'+iid)['status']=='issued' and req('/assets/'+aid)['availability']=='issued'
 # AS-03 damaged return (UI) → blocking maintenance job → verification releases the asset.
 page.goto(U+'/assets/return');page.get_by_role('link',name=req('/asset-issues/'+iid)['documentNo']).first.click();button('Receive return');choose('Condition on return','Damaged')
 fill('Damage / missing accessories','DEMO prism pole bent',True);ok('Record')
 i=req('/asset-issues/'+iid);assert i['status']=='closed' and i['maintenanceJob'] and req('/assets/'+aid)['availability']=='maintenance',i
 jid=i['maintenanceJob']['id'];page.goto(U+'/assets/maintenance/'+jid);button('Update job card');page.wait_for_url('**/edit');page.wait_for_timeout(600)
 fill('Started on',TODAY);fill('Completed on',TODAY);fill('Parts cost (₹)','2500');fill('Labour / service charge (₹)','800');fill('Work done / completion check','DEMO prism pole replaced, instrument checked');save('Save');saved('/assets/maintenance/')
 act('Submit for verification');assert req('/assets/'+aid)['availability']=='maintenance'
 login('maint.checker');page.goto(U+'/assets/maintenance/'+jid);act('Verify & release','DEMO verified collimation');assert req('/asset-maintenance/'+jid)['status']=='closed'
 login('asset.sky');assert req('/assets/'+aid)['availability']=='available'
 # AS-05 depreciation preview (UI) → finance posts.
 login('accounts');page.goto(U+'/assets/depreciation/new');page.wait_for_timeout(800);fill('Period from',str(date.today()-timedelta(days=30)));fill('Period to',TODAY);save('Compute preview');saved('/assets/depreciation/');did=rid()
 run=req('/asset-depreciation/'+did);line=[l for l in run['lines'] if l['tag']==TAG];assert line and float(line[0]['charge'])>0,run
 act('Submit')
 login('finance.checker');page.goto(U+'/assets/depreciation/'+did);act('Approve & post','DEMO monthly provision');assert req('/asset-depreciation/'+did)['status']=='posted'
 assert float(req('/assets/'+aid)['accumulated'])>0
 # AS-04 sale (UI) → finance retires.
 login('asset.sky');page.goto(U+'/assets/register/'+aid);button('Sale / scrap');page.wait_for_url('**/assets/disposal/new**');page.wait_for_timeout(600)
 fill('Sale value excl. GST (₹)','300000');fill('Buyer','DEMO Shree Survey Traders');fill('Authority / reference','DEMO committee minutes 7/2026');fill('Reason','DEMO surplus after deck completion');save();saved('/assets/disposal/');xid=rid()
 x=req('/asset-disposals/'+xid);assert float(x['gainLoss'])<0 and x['bookValueAt'],x
 act('Submit')
 login('finance.checker');page.goto(U+'/assets/disposal/'+xid);act('Approve & retire asset','DEMO committee approval verified')
 a=req('/assets/'+aid);assert a['status']=='disposed' and a['availability']=='disposed',a
 assert page.request.get(U+'/api/v1/assets/'+aid,headers={'Authorization':'Bearer '+ids['labour.sky']['token']}).status==404
 # PDFs
 for path,who,expect in [(f'/print/asset-card/{aid}','asset.sky','FIXED ASSET RECORD CARD'),(f'/print/asset-issue/{iid}','asset.sky','ASSET ISSUE / RETURN SLIP'),(f'/print/asset-disposal/{xid}','finance.checker','ASSET SALE NOTE'),
                         (f'/print/asset-depreciation/{did}','accounts','DEPRECIATION SCHEDULE'),(f'/print/asset-job/{jid}','asset.sky','MAINTENANCE JOB CARD')]:
  login(who);page.goto(U+path);page.locator('.print-doc').wait_for();page.wait_for_timeout(800)
  name=path.split('/')[2];page.pdf(path=str(OUT/f'{name}.pdf'),format='A4',landscape='depreciation' in path,print_background=True)
  txt=''.join(p.extract_text() for p in PdfReader(str(OUT/f'{name}.pdf')).pages).replace(' ','').replace('\n','')
  assert expect.replace(' ','') in txt,(path,txt[:300])
 # Responsive: no horizontal overflow on registers.
 login('finance.checker')
 for vw in [360,1440]:
  page.set_viewport_size({'width':vw,'height':900})
  for path in ['/assets/register','/assets/issue','/assets/return','/assets/maintenance','/assets/depreciation','/assets/disposal',f'/assets/register/{aid}',f'/assets/depreciation/{did}']:
   page.goto(U+path);page.wait_for_timeout(900);ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('assets journey ok',TAG)
