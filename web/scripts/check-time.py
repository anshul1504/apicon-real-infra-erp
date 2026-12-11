"""HR-10/11/13 live browser journey: QR check-in/out, team view, regularisation, leave with preview, OT → comp-off, register, setup.
JWTs stay in memory; screenshots stay in /tmp. Demo logins are created without a password."""
import json,random,subprocess,uuid
from datetime import date,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-time');OUT.mkdir(exist_ok=True)
NAMES=['hr.admin','hr.head','line.sky','eng.sky','pm.sky','emp.sky']
code=("import json;from iam.models import User,RoleAssignment;from core.models import Project,Site;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');org=p.org;s=Site.objects.filter(project=p).first()\n"
 "def mk(n,f,l,role=None,projects=None):\n u,_=User.objects.get_or_create(username=n,defaults={'first_name':f,'last_name':l,'org':org,'email':n+'@apicon.demo'})\n"
 " if role and not RoleAssignment.objects.filter(user=u,role_id=role,entity=p.entity,is_revoked=False).exists():\n  a=RoleAssignment.objects.create(user=u,role_id=role,org=org,entity=p.entity,all_projects=projects is None)\n  a.projects.set(projects or [])\n"
 "mk('hr.head','Kavita','Menon','HR_ADMIN');mk('line.sky','Suresh','Nair','LINE_MANAGER',[p]);mk('emp.sky','Ravi','Kumar')\n"
 "out={'site':str(s.pk)}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';TODAY=date.today()
D=[[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
P=[[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],[9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
def aadhaar():
 s=str(random.randint(2,9))+''.join(str(random.randint(0,9)) for _ in range(10));c=0
 for i,ch in enumerate(reversed(s)):c=D[c][P[(i+1)%8][int(ch)]]
 return s+str([0,4,3,2,1,5,6,7,8,9][c])
def workday(d,step=1):
 while d.weekday()==6 or (d.month,d.day) in {(1,26),(8,15),(10,2)}:d+=timedelta(days=step)
 return d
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
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  try:scope.locator('.ant-select').filter(has=page.get_by_label(lbl,exact=True)).filter(visible=True).last.locator('.ant-select-selector').click()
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
  page.wait_for_timeout(600)
 rid=lambda:page.url.rstrip('/').split('/')[-1].split('?')[0]
 def fill(lbl,v):
  try:page.get_by_label(lbl,exact=True).filter(visible=True).last.fill(v)
  except Exception:shot();raise
 def saved(base):
  try:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))
  except Exception:shot();raise
 # employee record for emp.sky (activated by a second HR admin)
 login('emp.sky');me=req('/employees/me')['employee']
 if not me or me['status'] not in ('active','notice'):
  login('hr.admin')
  drafts=[me] if me and me['status'] in ('draft','returned') else []
  if drafts:
   e=req(f"/employees/{drafts[0]['id']}");e=req(f"/employees/{e['id']}",{'expectedVersion':e['version'],'uan':'1'+str(random.randint(10**10,10**11-1))},method='PATCH')
  else:e=req('/employees',{'uan':'1'+str(random.randint(10**10,10**11-1)),'entityId':ids['hr.admin']['e'],'projectId':ids['hr.admin']['p'],'siteId':ids['site'],'firstName':'Ravi','lastName':'Kumar','designation':'Site Engineer (Structures)',
   'department':'execution','employmentType':'permanent','dateOfJoining':str(TODAY-timedelta(days=420)),'gender':'male','mobile':'98'+str(random.randint(10000000,99999999)),
   'aadhaar':aadhaar(),'basicMonthly':'26000','hraMonthly':'13000','ctcAnnual':'600000','userId':ids['emp.sky']['u']},201)
  go('employees',e,'submit');login('hr.head');go('employees',e,'approve')
 # HR-10 check-in / check-out from the site QR page
 login('emp.sky');page.goto(U+'/hr/attendance/punch?qr=APICON-MAIN');page.get_by_text('Site QR scanned').wait_for()
 if page.get_by_role('button',name='Check out').count():page.get_by_role('button',name='Check out').click();page.wait_for_timeout(1200)
 page.get_by_role('button',name='Check in').click();page.get_by_text('On shift since').wait_for()
 again=req('/attendance/punch',{'kind':'in','qr':'APICON-MAIN'});assert again['repeated'],again  # acceptance: repeated check-in → same punch
 page.screenshot(path=str(OUT/'punch-in.png'),full_page=True)
 page.get_by_role('button',name='Check out').click();page.get_by_role('button',name='Check in').wait_for()
 # team view (line manager)
 login('line.sky');page.goto(U+'/hr/attendance');page.get_by_text('Ravi Kumar').first.wait_for();page.screenshot(path=str(OUT/'team.png'),full_page=True)
 # HR-10 regularisation: on duty at the casting yard (supervisor approves) — gives attendance with time beyond the shift
 d=workday(TODAY-timedelta(days=random.randint(2,20)),-1)
 login('emp.sky');page.goto(U+f'/hr/regularizations/new?date={d}');choose('What needs correcting','On duty');fill('In time','07:00');fill('Out time','20:30')
 fill('Reason','DEMO segment casting at yard, no QR there');page.get_by_role('button',name='Save draft').click();saved('/hr/regularizations/');reg=rid()
 dup=req(f'/attendance-regularizations/{reg}');act('Send to supervisor')
 login('line.sky');page.goto(U+f'/hr/regularizations/{reg}');act('Approve');assert req(f'/attendance-regularizations/{reg}')['status']=='approved'
 # HR-13 OT → comp-off (site engineer raises, PM then HR approve)
 login('eng.sky');page.goto(U+f'/hr/overtime/new?date={d}&employee={me["id"] if me else req("/employees?search=Ravi")["items"][0]["id"]}');page.get_by_text('beyond the shift').wait_for()
 choose('Compensation','Comp-off credit');page.wait_for_timeout(400);fill('Comp-off (minutes)','240');fill('Work done','DEMO precast segment casting S12–S14')
 page.get_by_role('button',name='Save draft').click();saved('/hr/overtime/');ot=rid();act('Send to supervisor')
 login('pm.sky');page.goto(U+f'/hr/overtime/{ot}');act('Approve')
 login('hr.head');page.goto(U+f'/hr/overtime/{ot}');act('Approve');c=req(f'/overtime-claims/{ot}');assert c['status']=='approved' and c['creditUnits']=='0.5',c
 # HR-11 leave with live preview → manager approves → balances
 lv=workday(TODAY+timedelta(days=random.randint(20,80)))
 login('emp.sky');page.goto(U+'/hr/leaves/new');choose('Leave type','CL');fill('From',str(lv));fill('To',str(lv));fill('Reason','DEMO family function')
 page.get_by_text('Within balance').wait_for();page.screenshot(path=str(OUT/'leave-preview.png'),full_page=True)
 page.get_by_role('button',name='Save draft').click();saved('/hr/leaves/');lid=rid();act('Send for approval')
 login('line.sky');page.goto(U+f'/hr/leaves/{lid}');act('Approve');assert req(f'/leave-requests/{lid}')['status']=='approved'
 login('emp.sky');page.goto(U+'/hr/leave-balances');page.get_by_text('Compensatory off').wait_for();page.screenshot(path=str(OUT/'balances.png'),full_page=True)
 # HR-10 register + freeze draft (cancelled afterwards so the month stays open on the demo DB)
 login('hr.admin');page.goto(U+'/hr/attendance/register');page.get_by_text('Monthly attendance register').wait_for();page.wait_for_timeout(1500);page.screenshot(path=str(OUT/'register.png'),full_page=True)
 prev=(TODAY.replace(day=1)-timedelta(days=1)).strftime('%Y-%m')
 existing=[x for x in req('/attendance-periods?all=1')['items'] if x['periodStart'].startswith(prev) and x['status'] not in ('cancelled','rejected')]
 if not existing:
  fr=req('/attendance-periods',{'entityId':ids['hr.admin']['e'],'month':prev},201);page.goto(U+f'/hr/attendance-periods/{fr["id"]}');page.get_by_text('Summary').first.wait_for()
  page.screenshot(path=str(OUT/'freeze.png'),full_page=True);go('attendance-periods',fr,'cancel','DEMO journey — keep month open')
 page.goto(U+'/hr/time-setup');page.get_by_text('Night pour').wait_for();page.goto(U+'/hr/time-setup?tab=leave');page.get_by_text('Earned leave').wait_for()
 for vw in (360,1440):
  page.set_viewport_size({'width':vw,'height':900})
  for who,path in [('emp.sky','/hr/attendance/punch'),('emp.sky','/hr/leaves/new'),('line.sky','/hr/attendance'),('hr.admin','/hr/attendance/register'),('hr.admin','/hr/time-setup'),('emp.sky',f'/hr/overtime/{ot}'),('emp.sky',f'/hr/leaves/{lid}')]:
   login(who);page.goto(U+path);page.wait_for_timeout(1200)
   if path!='/hr/attendance/register':ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('time journey ok')
