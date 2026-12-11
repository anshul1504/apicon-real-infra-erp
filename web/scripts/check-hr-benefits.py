"""HR-03/06/07/09 + HR-15/16/17/18 live browser check: every new HR page opens for the right role without JS errors or 5xx,
and one expense claim runs draft → submit (employee, in the UI) → manager approve (in the UI). Creates the benefits / redev.sky /
parking demo logins if missing (no password set — JWTs stay in memory). Screenshots in /tmp/bridgelink-hr2."""
import json,subprocess,uuid
from datetime import date,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-hr2');OUT.mkdir(exist_ok=True)
NAMES=['hr.admin','hr.head','emp.sky','line.sky','finance.checker','benefits','redev.sky','parking','mgmt']
code=("import json;from iam.models import User,RoleAssignment;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');org=p.org\n"
 "for n,f,l,role,allp in [('benefits','Benefits','Admin','BENEFITS_ADMIN',True),('redev.sky','Rehab','Officer','REDEVELOPMENT_OFFICER',False),('parking','Parking','Operator','PARKING_OPERATOR',True)]:\n"
 " u,_=User.objects.get_or_create(username=n,defaults={'first_name':f,'last_name':l,'org':org,'email':n+'@apicon.demo'})\n"
 " if not RoleAssignment.objects.filter(user=u,role_id=role,entity=p.entity,is_revoked=False).exists():\n"
 "  a=RoleAssignment.objects.create(user=u,role_id=role,org=org,entity=p.entity,all_projects=allp)\n"
 "  allp or a.projects.set([p])\n"
 "out={}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';TODAY=date.today()
PAGES={'emp.sky':['/hr/dashboard','/hr/claims','/hr/claims/new','/hr/travel','/hr/my-cover','/hr/evaluation'],
 'hr.admin':['/hr/claims','/hr/claims/policy','/hr/insurance','/hr/insurance/new','/hr/reviews','/hr/reviews/new','/hr/mis','/hr/dashboard'],
 'finance.checker':['/hr/claims'],'benefits':['/hr/insurance','/hr/insurance/new'],'redev.sky':['/hr/tenants','/hr/tenants/new'],
 'parking':['/hr/parking','/hr/parking/new'],'mgmt':['/hr/mis','/hr/tenants']}
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='emp.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200):
  h={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.fetch(U+'/api/v1'+path,method='POST' if body is not None else 'GET',headers=h,data=body)
  assert r.status==expected,(path,r.status,r.text()[:800]);return r.json()
 def shot(n='failed-step'):page.screenshot(path=str(OUT/f'{n}.png'),full_page=True)
 def act(label,note=None):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
  d=page.get_by_role('dialog');d.wait_for()
  if note:d.get_by_label('Note / reason').fill(note)
  d.get_by_role('button',name='Confirm',exact=True).click()
  try:d.wait_for(state='hidden')
  except Exception:shot();raise
  page.wait_for_timeout(700)
 for who,paths in PAGES.items():
  login(who)
  for path in paths:
   n=len(errors)+len(failures);page.goto(U+path);page.wait_for_load_state('networkidle');page.wait_for_timeout(500)
   body=page.locator('main, .ant-layout-content').first.inner_text()
   bad='Something went wrong' in body or 'Not permitted' in body
   shot((who+path).replace('/','_'))
   print(('FAIL ' if bad or len(errors)+len(failures)>n else 'ok   ')+who.ljust(16)+path)
   assert not bad,(who,path,body[:300])
 # claim journey: employee submits from the detail page, manager approves from theirs
 login('emp.sky');me=req('/employees/me')['employee'];assert me and me['status'] in ('active','notice'),'run check-time.py first (links emp.sky)'
 cat={x['code']:x['id'] for x in req('/expense-claims/choices')['categories']}
 d1=TODAY-timedelta(days=4)
 c=next((x for x in req('/expense-claims?mine=1')['items'] if x['status']=='draft' and x['purpose'].startswith('DEMO')),None) or req('/expense-claims',{'kind':'travel','purpose':'DEMO — NHAI pier P4 review','tripFrom':'Mumbai','tripTo':'Nagpur','cityClass':'B','channel':'bank',
  'startDate':str(d1),'endDate':str(d1+timedelta(days=1)),'lines':[{'categoryId':cat['FARE'],'date':str(d1),'amount':'1850','vendor':'IRCTC','receiptNo':'DEMO-'+uuid.uuid4().hex[:8]}]},201)
 page.goto(U+f"/hr/claims/{c['id']}");page.get_by_role('button',name='Submit').first.wait_for();act('Submit');shot('claim-submitted')
 login('line.sky');page.goto(U+f"/hr/claims/{c['id']}");page.get_by_role('button',name='Approve').first.wait_for();act('Approve','DEMO — trip confirmed');shot('claim-approved')
 st=req(f"/expense-claims/{c['id']}")['status'];print('claim',c['documentNo'],'→',st);assert st not in ('draft','submitted'),st
 b.close()
print('errors',errors);print('5xx',failures);assert not errors and not failures
print('HR benefits/property browser check OK')
