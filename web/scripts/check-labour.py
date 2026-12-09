"""LB-01–07 live browser journey. JWTs stay in memory; private screenshots/PDF stay in /tmp."""
import json,random,subprocess,uuid
from datetime import date,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-labour');OUT.mkdir(exist_ok=True)
NAMES=['payroll','rate.checker','labour.sky','eng.sky','pm.sky','finance.checker','accounts','pm.met']
code="import json;from iam.models import User;from core.models import Project;from vendors.models import Vendor;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');v=Vendor.objects.get(legal_name='Konkan Piling Works Pvt Ltd');out={'_x':[str(v.pk),str(p.sites.get(code='S1').pk)]};\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
VENDOR,S1=ids.pop('_x');U='http://localhost:5173';TAG=uuid.uuid4().hex[:4].upper()
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='payroll';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200,method=None):
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  box=scope.get_by_label(lbl,exact=True).filter(visible=True).last;scope.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click()
  opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for();opt.click();page.wait_for_timeout(200)
 def act(label,note=None):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);raise
  page.get_by_role("dialog").wait_for()
  if note:page.get_by_role('dialog').get_by_label('Note / reason').fill(note)
  page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.get_by_role('dialog').wait_for(state='hidden');page.wait_for_timeout(500)
 rid=lambda:page.url.rstrip('/').split('/')[-1].split('?')[0]
 def saved(base):
  try:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))
  except Exception:page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);print('ALERTS',page.locator('.ant-alert, .ant-form-item-explain').all_inner_texts());raise
 def fill(lbl,v):page.get_by_label(lbl,exact=True).filter(visible=True).last.fill(v)
 def save(btn='Save draft'):
  try:page.get_by_role('button',name=btn,exact=True).click()
  except Exception:page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);raise

 # LB-02 labour type (UI) → rate checker approves (UI).
 login('payroll');page.goto(U+'/labour/types/new');fill('Code','BB'+TAG);fill('Trade name','DEMO Bar bender '+TAG);choose('Maps to DPR / DLR trade','Bar Bender');save();saved('/labour/types/');tid=rid()
 page.locator('button:visible').filter(has_text='Submit').first.wait_for();act('Submit')
 login('rate.checker');page.goto(U+'/labour/types/'+tid);act('Approve','DEMO category matches minimum wages schedule');assert req('/labour-trades/'+tid)['status']=='approved'
 # LB-03 contractor rate card (UI) → approve; preview shows it.
 login('payroll');page.goto(U+'/labour/rates/new');choose('Labour type','BB'+TAG);choose('Contractor','Konkan');page.get_by_label('Rate (₹)',exact=True).fill('720')
 page.get_by_label('Valid from',exact=True).fill(str(date.today()-timedelta(days=60)));fill('Basis / notification reference','DEMO CLC minimum wages Area A + VDA');save();saved('/labour/rates/');rateid=rid()
 page.locator('button:visible').filter(has_text='Submit').first.wait_for();act('Submit')
 login('rate.checker');page.goto(U+'/labour/rates/'+rateid);act('Approve','DEMO above notified minimum');assert req('/labour-rates/'+rateid)['status']=='approved'
 login('payroll');page.goto(U+'/labour/rates');choose('Trade','BB'+TAG);choose('Contractor','Konkan');page.locator(".ant-alert").get_by_text("₹720.00 / day").wait_for()
 # LB-01 worker onboarding (UI) with duplicate guard → engineer verifies.
 aad=str(random.randint(10**11,10**12-1))
 login('labour.sky');page.goto(U+'/labour/master/new');fill('Full name','DEMO Ramesh '+TAG);fill('Mobile','98'+str(random.randint(10**7,10**8-1)));page.get_by_label('Identity number',exact=True).fill(aad)
 choose('Labour type','BB'+TAG);choose('Engaged through','Konkan');choose('Site','S1');fill('BOCW welfare board reg. no.','MH/BOCW/DEMO/'+TAG);fill('Bank a/c (last 4)','4321');fill('IFSC','SBIN0001234');page.get_by_label('Active from',exact=True).fill(str(date.today()-timedelta(days=50)));page.get_by_label('Safety induction on',exact=True).fill(str(date.today()-timedelta(days=50)));save();saved('/labour/master/');wid=rid()
 page.locator('button:visible').filter(has_text='Submit').first.wait_for();act('Submit')
 login('eng.sky');page.goto(U+'/labour/master/'+wid);act('Verify & activate');w=req('/labour-workers/'+wid);assert w['status']=='active' and aad not in json.dumps(w)
 login('labour.sky');page.goto(U+'/labour/master/new');page.get_by_label('Identity number',exact=True).fill(aad);page.get_by_text('This identity is already registered').wait_for()
 # LB-04 roster on a free day (UI) → QR scan in/out (UI) → confirm.
 used={x['workDate'] for x in req(f"/labour-attendance?project={ids['labour.sky']['p']}&site={S1}&contractor={VENDOR}&from={date.today()-timedelta(days=44)}")['items'] if x['status'] not in ('cancelled','rejected') and x['shift']=='day'}
 on=next(str(date.today()-timedelta(days=i)) for i in range(1,44) if str(date.today()-timedelta(days=i)) not in used)
 page.goto(U+'/labour/attendance/new');choose('Site','S1');choose('Contractor','Konkan');page.get_by_label('Date',exact=True).fill(on);save('Open roster');saved('/labour/attendance/');sid=rid()
 for t in ['08:00','08:00','17:30']:
  page.get_by_label('Worker QR or number').fill(w['documentNo']);page.get_by_label('Time',exact=True).fill(t);page.get_by_role('button',name='Record scan').click();page.wait_for_timeout(700)
 sh=req('/labour-attendance/'+sid);mine=[l for l in sh['lines'] if l['workerId']==wid];assert len(mine)==1 and mine[0]['present'] and mine[0]['otHours']=='1.5',mine
 act('Submit');login('eng.sky');page.goto(U+'/labour/attendance/'+sid);act('Confirm attendance');assert req('/labour-attendance/'+sid)['status']=='approved'
 # LB-05 wage run (UI) direct pay → finance approves.
 login('payroll');page.goto(U+'/labour/wages/new');choose('Labour of','Konkan');choose('Payment responsibility','Company pays');page.get_by_label('Period from',exact=True).fill(on);page.get_by_label('Period to',exact=True).fill(on);save('Compute wage sheet');saved('/labour/wages/');runid=rid()
 run=req('/labour-wages/'+runid);line=[l for l in run['lines'] if l['workerId']==wid][0];assert line['gross']=='990' and not line['exception'],line  # 720 + 1.5 h OT × 90/h × 2
 act('Submit');login('finance.checker');page.goto(U+'/labour/wages/'+runid);act('Approve wage run');assert req('/labour-wages/'+runid)['status']=='approved'
 # LB-06 payment (UI): failure keeps it due, retry succeeds on the same obligation.
 login('accounts');page.goto(U+'/labour/payments/new?run='+runid);page.get_by_label('Company debit account',exact=True).fill('DEMO HDFC CA 0042');save();saved('/labour/payments/');pid=rid()
 act('Submit');login('finance.checker');page.goto(U+'/labour/payments/'+pid);act('Approve disbursement')
 login('accounts');page.goto(U+'/labour/payments/'+pid);row=page.locator('tr').filter(has_text='DEMO Ramesh '+TAG)
 row.get_by_role('button',name='Failed').click();page.get_by_role('dialog').get_by_placeholder('Account dormant / IFSC mismatch').fill('DEMO account dormant');page.get_by_role('dialog').get_by_role('button',name='Record').click();page.wait_for_timeout(800)
 pb=req('/labour-payments/'+pid);pl=[l for l in pb['lines'] if l['worker']=='DEMO Ramesh '+TAG][0];assert pl['state']=='failed'
 row.get_by_role('button',name='Paid').click();page.get_by_role('dialog').locator('input').fill('DEMOUTR'+TAG+str(random.randint(1000,9999)));page.get_by_role('dialog').get_by_role('button',name='Record').click();page.wait_for_timeout(800)
 pl=[l for l in req('/labour-payments/'+pid)['lines'] if l['worker']=='DEMO Ramesh '+TAG][0];assert pl['state']=='success' and len(pl['attempts'])==2
 # LB-07 count report.
 login('pm.sky');page.goto(U+'/labour/contractor-count');page.get_by_label('From',exact=True).fill(on);page.get_by_label('To',exact=True).fill(on);page.get_by_text('Count by trade').wait_for();page.wait_for_timeout(800)
 rep=req(f"/labour-count?project={ids['pm.sky']['p']}&from={on}&to={on}");assert any(r['trade']=='BB'+TAG and r['confirmed']==1 for r in rep['rows']),rep['rows']
 assert page.request.get(U+'/api/v1/labour-wages',headers={'Authorization':'Bearer '+ids['labour.sky']['token']}).json()['items']==[]
 # PDFs
 for path,expect in [(f'/print/wage-register/{runid}','REGISTER OF WAGES'),(f'/print/muster-roll/{sid}','MUSTER ROLL'),(f'/print/wage-payment/{pid}','WAGE PAYMENT ADVICE'),(f'/print/labour-card/{wid}','WORKER IDENTITY')]:
  login('payroll' if 'card' not in path and 'muster' not in path else 'labour.sky');page.goto(U+path);page.locator('.print-doc').wait_for();page.wait_for_timeout(800)
  name=path.split('/')[2];page.pdf(path=str(OUT/f'{name}.pdf'),format='A4',landscape='wage-register' in path,print_background=True)
  txt=''.join(p.extract_text() for p in PdfReader(str(OUT/f'{name}.pdf')).pages).replace(' ','')
  assert expect.replace(' ','') in txt,(path,txt[:300])
 # Responsive: no horizontal overflow on registers.
 login('payroll')
 for vw in [360,1440]:
  page.set_viewport_size({'width':vw,'height':900})
  for path in ['/labour/master','/labour/types','/labour/rates','/labour/attendance','/labour/wages','/labour/payments','/labour/contractor-count',f'/labour/wages/{runid}',f'/labour/master/{wid}']:
   page.goto(U+path);page.wait_for_timeout(900);ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('labour journey ok',TAG)
