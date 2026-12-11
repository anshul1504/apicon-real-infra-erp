"""HR-05/08/12 live browser journey: statutory rules sign-off, loan request → HR → finance → disbursement, payroll run preview →
hold exceptions → lock → checker → finance posts the journal → slips published → employee payslip + print.
Uses an old month (6 months back, remarks DEMO) so current attendance stays open. JWTs stay in memory; screenshots in /tmp."""
import json,subprocess,uuid
from datetime import date,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-payroll');OUT.mkdir(exist_ok=True)
NAMES=['hr.admin','hr.head','payroll','payroll.checker','finance.checker','emp.sky']
code=("import json;from iam.models import User,RoleAssignment;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');org=p.org\n"
 "u,_=User.objects.get_or_create(username='payroll.checker',defaults={'first_name':'Payroll','last_name':'Checker','org':org,'email':'payroll.checker@apicon.demo'})\n"
 "RoleAssignment.objects.filter(user=u,role_id='PAYROLL_CHECKER',entity=p.entity,is_revoked=False).exists() or RoleAssignment.objects.create(user=u,role_id='PAYROLL_CHECKER',org=org,entity=p.entity,all_projects=True)\n"
 "from hr.models import Employee\nEmployee.objects.filter(user__username='emp.sky',bank_account='').update(bank_name='State Bank of India',bank_account='30011223344',ifsc='SBIN0001234')  # DEMO bank for the salary file\n"
 "out={}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';TODAY=date.today()
m=TODAY.replace(day=1)
for _ in range(6):m=(m-timedelta(days=1)).replace(day=1)
MONTH=m.strftime('%Y-%m')
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='hr.admin';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200,method=None):
  h={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers=h,data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def go(path,d,action,note='',expected=200):
  cur=req(f'/{path}/{d["id"]}');return req(f'/{path}/{d["id"]}/transitions',{'expectedVersion':cur['version'],'action':action,'note':note},expected)
 def shot():page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);print('ALERTS',page.locator('.ant-alert, .ant-form-item-explain, .ant-message').all_inner_texts())
 def choose(lbl,text):
  try:page.locator('.ant-select').filter(has=page.get_by_label(lbl,exact=True)).filter(visible=True).last.locator('.ant-select-selector').click()
  except Exception:shot();raise
  page.keyboard.type(text);page.wait_for_timeout(300)
  opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for();opt.click();page.wait_for_timeout(200)
 def act(label,note=None):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
  d=page.get_by_role('dialog');d.wait_for()
  if note:d.get_by_label('Note / reason').fill(note)
  d.get_by_role('button',name='Confirm',exact=True).click()
  try:d.wait_for(state='hidden')
  except Exception:shot();raise
  page.wait_for_timeout(700)
 rid=lambda:page.url.rstrip('/').split('/')[-1].split('?')[0]
 def fill(lbl,v):
  try:page.get_by_label(lbl,exact=True).filter(visible=True).last.fill(v)
  except Exception:shot();raise
 def saved(base):
  try:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))
  except Exception:shot();raise
 login('emp.sky');me=req('/employees/me')['employee'];assert me and me['status'] in ('active','notice'),'run check-time.py first (links emp.sky)'
 # HR-08 statutory rules: maker drafts in the UI, payroll checker signs off
 login('payroll');cfgs=[x for x in req('/payroll-configs?all=1')['items'] if x['status']=='approved' and x['effectiveFrom']<=f'{MONTH}-01']
 page.goto(U+'/hr/pf');page.get_by_text('PF & statutory rules').first.wait_for()
 if not cfgs:
  page.goto(U+'/hr/pf/new');page.get_by_text('Profession tax slabs').wait_for();fill('Effective from (month)',m.replace(month=4 if m.month>=4 else m.month).strftime('%Y-%m'))
  fill('Notes / notification reference','DEMO EPFO / ESIC current rates');page.get_by_role('button',name='Save draft').click();saved('/hr/pf/');cid=rid()
  act('Send for payroll sign-off');page.screenshot(path=str(OUT/'rules.png'),full_page=True)
  login('payroll.checker');page.goto(U+f'/hr/pf/{cid}');act('Sign off');assert req(f'/payroll-configs/{cid}')['status']=='approved'
 # HR-05 salary advance: employee requests in the UI → HR → finance → disbursed with UTR
 login('emp.sky');page.goto(U+'/hr/loans/new');page.get_by_text('Loan / advance request').first.wait_for()
 open_adv=[x for x in req('/employee-loans?mine=1')['items'] if x['kind']=='festival_advance' and x['status'] in ('draft','returned','in_review','approved','active')]
 if not open_adv:
  choose('Type','Festival advance');page.get_by_label('Amount (₹)').fill('6000');page.get_by_label('Instalments (months)').fill('3');fill('Purpose','DEMO Diwali festival advance')
  page.get_by_text('Recovery ₹2,000 × 3').wait_for();page.get_by_role('button',name='Save draft').click();saved('/hr/loans/');lid=rid();act('Send to HR')
  login('hr.admin');page.goto(U+f'/hr/loans/{lid}');act('Approve')
  login('finance.checker');page.goto(U+f'/hr/loans/{lid}');act('Approve');act('Disburse','DEMO UTR SBIN26112600123')
  page.get_by_text('Recovery schedule').wait_for();page.screenshot(path=str(OUT/'loan.png'),full_page=True)
  assert req(f'/employee-loans/{lid}')['status']=='active'
 # HR-12 payroll for an old month: freeze attendance (if needed) → run → hold exceptions → lock → checker → finance → publish
 login('hr.admin');per=[x for x in req('/attendance-periods?all=1')['items'] if x['periodStart'].startswith(MONTH) and x['status'] not in ('cancelled','rejected')]
 if not per:
  fr=req('/attendance-periods',{'entityId':ids['hr.admin']['e'],'month':MONTH},201);go('attendance-periods',fr,'submit');login('hr.head');go('attendance-periods',fr,'approve')
 elif per[0]['status']!='approved':
  fr=per[0]
  if fr['status'] in ('draft','returned'):go('attendance-periods',fr,'submit')
  login('hr.head');go('attendance-periods',fr,'approve')
 login('payroll');runs=[x for x in req('/payroll-runs?all=1')['items'] if x['periodStart'].startswith(MONTH) and x['kind']=='regular' and x['status'] not in ('cancelled','rejected','reversed')]
 page.goto(U+'/hr/payroll');page.get_by_text('Generate run').wait_for()
 if not runs:
  page.get_by_role('button',name='Generate run').click();dlg=page.get_by_role('dialog');dlg.wait_for();dlg.get_by_label('Month').fill(MONTH);dlg.get_by_label('Remarks').fill('DEMO payroll journey')
  dlg.get_by_role('button',name='Generate preview').click();saved('/hr/payroll/');run={'id':rid()}
 else:run=runs[0];page.goto(U+f"/hr/payroll/{run['id']}")
 page.get_by_text('Salary register').wait_for();r=req(f"/payroll-runs/{run['id']}")
 if r['status'] in ('draft','returned'):
  for L in r['lines']:
   if L['status']=='hold' and L['holdReason'].startswith('DEMO'):
    cur=req(f"/payroll-runs/{run['id']}");req(f"/payroll-runs/{run['id']}/hold",{'expectedVersion':cur['version'],'employeeId':L['employee']['id'],'reason':''})
  r=req(f"/payroll-runs/{run['id']}")
  for L in r['lines']:
   if L['status']=='exception':
    cur=req(f"/payroll-runs/{run['id']}");req(f"/payroll-runs/{run['id']}/hold",{'expectedVersion':cur['version'],'employeeId':L['employee']['id'],'reason':'DEMO identifiers pending'})
  page.reload();page.get_by_text('Salary register').wait_for();page.screenshot(path=str(OUT/'run-preview.png'),full_page=True)
  act('Lock & send to checker')
 r=req(f"/payroll-runs/{run['id']}")
 if r['status']=='in_review':login('payroll.checker');page.goto(U+f"/hr/payroll/{run['id']}");act('Approve payroll')
 r=req(f"/payroll-runs/{run['id']}")
 if r['status']=='approved':
  login('finance.checker');page.goto(U+f"/hr/payroll/{run['id']}");act('Post journal');assert req(f"/payroll-runs/{run['id']}/transitions",{'expectedVersion':req(f"/payroll-runs/{run['id']}")['version'],'action':'post','note':''},409)['code']=='ALREADY_POSTED'
  page.get_by_role('tab',name='Journal (1)').click();page.get_by_text('SALARY_AND_WAGES').first.wait_for();page.screenshot(path=str(OUT/'journal.png'),full_page=True)
 r=req(f"/payroll-runs/{run['id']}")
 if r['status']=='posted':login('payroll');page.goto(U+f"/hr/payroll/{run['id']}");act('Publish slips')
 assert req(f"/payroll-runs/{run['id']}")['status']=='published'
 # employee sees the slip and prints it
 login('emp.sky');page.goto(U+'/hr/payslips');page.get_by_text(m.strftime('%b %Y')).first.wait_for();page.get_by_text(m.strftime('%b %Y')).first.click()
 page.get_by_text('Net pay').first.wait_for();sid=rid();page.screenshot(path=str(OUT/'payslip.png'),full_page=True)
 page.goto(U+f'/print/payslip/{sid}');page.get_by_text('SALARY SLIP').wait_for();page.screenshot(path=str(OUT/'payslip-print.png'),full_page=True)
 for vw in (360,1440):
  page.set_viewport_size({'width':vw,'height':900})
  for who,path in [('payroll',f"/hr/payroll/{run['id']}"),('payroll','/hr/payroll'),('payroll','/hr/pf'),('emp.sky','/hr/loans'),('emp.sky',f'/hr/payslips/{sid}'),('finance.checker','/hr/loans')]:
   login(who);page.goto(U+path);page.wait_for_timeout(1200)
   ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('payroll journey ok')
