"""HR-01/02/04/14 live browser journey. JWTs stay in memory; screenshots stay in /tmp. Demo logins are created without a password."""
import io,json,random,subprocess,uuid
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-hr');OUT.mkdir(exist_ok=True)
NAMES=['hr.admin','hr.head','line.sky','line.met','pm.sky','pm.met','payroll','emp.sky']
code=("import json;from iam.models import User,RoleAssignment;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');m=Project.objects.exclude(code='SKY').filter(entity=p.entity).order_by('code').first();org=p.org\n"
 "def mk(n,f,l,role=None,projects=None):\n u,_=User.objects.get_or_create(username=n,defaults={'first_name':f,'last_name':l,'org':org,'email':n+'@apicon.demo'})\n"
 " if role and not RoleAssignment.objects.filter(user=u,role_id=role,entity=p.entity,is_revoked=False).exists():\n  a=RoleAssignment.objects.create(user=u,role_id=role,org=org,entity=p.entity,all_projects=projects is None)\n  a.projects.set(projects or [])\n"
 "mk('hr.head','Kavita','Menon','HR_ADMIN');mk('line.sky','Suresh','Nair','LINE_MANAGER',[p]);mk('line.met','Farhan','Ali','LINE_MANAGER',[m]);mk('emp.sky','Ravi','Kumar');mk('payroll','Payroll','Maker','PAYROLL_MAKER')\n"
 "out={'met':str(m.pk)}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';TAG='DH'+uuid.uuid4().hex[:4].upper();TODAY=date.today()
D=[[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
P=[[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],[9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
def aadhaar():
 s=str(random.randint(2,9))+''.join(str(random.randint(0,9)) for _ in range(10));c=0
 for i,ch in enumerate(reversed(s)):c=D[c][P[(i+1)%8][int(ch)]]
 return s+str([0,4,3,2,1,5,6,7,8,9][c])
PAN='DMO'+random.choice('ABCDEFGHIJ')+random.choice('KLMNOPQRS')+str(random.randint(1000,9999))+'F'
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='hr.admin';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200,method=None,multipart=None):
  h={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None or multipart else 'GET'),headers=h,data=body,multipart=multipart)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def go(path,d,action,note='',expected=200):
  cur=req(f'/{path}/{d["id"]}');return req(f'/{path}/{d["id"]}/transitions',{'expectedVersion':cur['version'],'action':action,'note':note},expected)
 def shot():page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);print('ALERTS',page.locator('.ant-alert, .ant-form-item-explain').all_inner_texts(),'BUTTONS',page.locator('button:visible').all_inner_texts())
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  box=page.get_by_label(lbl,exact=True)
  try:scope.locator('.ant-select').filter(has=box).filter(visible=True).last.locator('.ant-select-selector').click()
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
 def attach(d,owner):
  from PIL import Image
  buf=io.BytesIO();Image.new('RGB',(40,40),'white').save(buf,format='PNG')
  f=req('/files/uploads',multipart={'entityId':d['entityId'],'ownerType':owner,'ownerId':d['id'],'operationId':str(uuid.uuid4()),'file':{'name':'scan.png','mimeType':'image/png','buffer':buf.getvalue()}},expected=201)
  req(f"/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']})

 # HR-01 employee: HR admin creates in the UI → second HR admin verifies & activates in the UI.
 login('hr.admin');page.goto(U+'/hr/employees/new');page.wait_for_timeout(1200)
 fill('First name','DEMO '+TAG);fill('Last name','Engineer');fill('Designation','DEMO Site Engineer (Structures)');fill('Date of joining',str(TODAY-timedelta(days=10)));page.keyboard.press('Escape')
 choose('Project (blank = head office)','SKY');fill('Mobile','98'+str(random.randint(10000000,99999999)));fill('PAN',PAN);fill('Aadhaar (12 digits)',aadhaar())
 fill('Date of birth','1995-03-14');page.keyboard.press('Escape');fill('Basic (monthly ₹)','26000');fill('HRA (monthly ₹)','13000');fill('Special allowance (₹)','16000');fill('CTC (annual ₹)','780000')
 fill('Bank','SBI');fill('Account no.','300'+str(random.randint(10000000,99999999)));fill('IFSC','SBIN0001234')
 page.get_by_role('button',name='Save draft',exact=True).click();saved('/hr/employees/');eid=rid()
 e=req('/employees/'+eid);assert e['status']=='draft' and e['aadhaar'].startswith('XXXX XXXX'),e
 act('Send for HR verification')
 login('hr.head');page.goto(U+'/hr/employees/'+eid);act('Verify & activate','DEMO joining documents checked')
 e=req('/employees/'+eid);assert e['status']=='active' and len(e['assignments'])==1,e
 # Field sections: site line manager sees roster only; payroll sees pay; the UI hides the restricted cards.
 login('line.sky');page.goto(U+'/hr/employees/'+eid);page.get_by_text('Employment (roster)').wait_for()
 assert page.get_by_text('Pay & statutory').count()==0 and page.get_by_text('Personal & identity').count()==0
 assert 'basicMonthly' not in req('/employees/'+eid)
 login('payroll');page.goto(U+'/hr/employees/'+eid);page.get_by_text('Pay & statutory').wait_for();assert page.get_by_text('Personal & identity').count()==0
 # Effective-dated pay revision in the UI (future date) → HR head approves → not applied before its date.
 login('hr.admin');page.goto(U+'/hr/changes/new?employee='+eid);page.wait_for_timeout(1000)
 choose('What is changing','Pay revision');fill('Effective from',str(TODAY+timedelta(days=20)));page.keyboard.press('Escape');fill('Basic (monthly)','29000');fill('Reason / authority','DEMO annual increment')
 page.get_by_role('button',name='Save draft',exact=True).click();saved('/hr/changes/');cid=rid();act('Send for HR approval')
 login('hr.head');page.goto(U+'/hr/changes/'+cid);act('Approve')
 ch=req('/employee-changes/'+cid);assert ch['status']=='approved' and not ch['appliedAt'];assert req('/employees/'+eid)['basicMonthly']=='26000.00'
 # HR-14 ⭐ crane-operator licence: needs validity + scanned copy → HR head verifies in the UI; shows in expiring tab.
 login('hr.admin');assert req('/employee-documents',{'employeeId':eid,'docType':'crane_operator','docNumber':'DEMO/CO/'+TAG},422)['fieldErrors']['validTo']
 dc=req('/employee-documents',{'employeeId':eid,'docType':'crane_operator','docNumber':'DEMO/CO/'+TAG,'issuedBy':'DEMO RTO training cell','validTo':str(TODAY+timedelta(days=12))},201)
 assert go('employee-documents',dc,'submit',expected=422)['code']=='EVIDENCE_REQUIRED';attach(dc,'hr.employeedocument');go('employee-documents',dc,'submit')
 login('hr.head');page.goto(U+'/hr/documents/'+dc['id']);act('Verify');dc=req('/employee-documents/'+dc['id']);assert dc['status']=='verified' and dc['state']=='expiring',dc
 page.goto(U+'/hr/documents');page.get_by_role('tab',name='Expiring / expired (30 days)').click();page.get_by_text(dc['documentNo']).first.wait_for()
 # HR-04 transfer SKY → MET: releasing PM, receiving PM, HR — in the UI.
 login('hr.admin');tr=req('/employee-transfers',{'employeeId':eid,'toProjectId':ids['met'],'toDepartment':'execution','reason':'DEMO viaduct launching','effectiveDate':str(TODAY+timedelta(days=30))},201)
 assert req('/employee-transfers',{'employeeId':eid,'toProjectId':ids['met'],'toDepartment':'execution','reason':'DEMO clash','effectiveDate':str(TODAY+timedelta(days=31))},409)['code']=='OVERLAPPING_TRANSFER'
 go('employee-transfers',tr,'submit')
 for who in ['pm.sky','pm.met','hr.head']:login(who);page.goto(U+'/hr/transfers/'+tr['id']);act('Approve')
 tr=req('/employee-transfers/'+tr['id']);assert tr['status']=='approved' and not tr['appliedAt'],tr
 # HR-02 recruitment: line manager raises a requisition in the UI → HR opens → candidate, duplicate, import, interview by assignment, offer, conversion.
 login('line.sky');page.goto(U+'/hr/vacancies/new');page.wait_for_timeout(1000)
 fill('Vacancy title','DEMO Structural engineer '+TAG);fill('Designation','Engineer (Structures)');fill('Budget CTC (annual ₹)','900000')
 page.get_by_role('button',name='Save draft',exact=True).click();saved('/hr/vacancies/');vid=rid();act('Send to HR')
 login('hr.admin');page.goto(U+'/hr/vacancies/'+vid);act('Approve & open');assert req('/vacancies/'+vid)['status']=='open'
 page.goto(U+f'/hr/candidates/new?vacancy={vid}');page.wait_for_timeout(1000)
 mail=f'demo.{TAG.lower()}@example.com';fill('First name','DEMO Anita '+TAG);fill('Email',mail);fill('Mobile','97'+str(random.randint(10000000,99999999)));fill('Experience (years)','6')
 page.get_by_role('button',name='Save',exact=True).click();saved('/hr/candidates/');cand=rid()
 assert req('/candidates',{'vacancyId':vid,'firstName':'DEMO copy','email':mail.upper()},409)['code']=='DUPLICATE_CANDIDATE'
 imp=req('/candidates/import',{'vacancyId':vid,'csv':f'First name,Email\nDEMO Import {TAG},imp.{TAG.lower()}@example.com\nDEMO again,{mail}\n'})
 assert len(imp['created'])==1 and len(imp['duplicates'])==1,imp
 page.goto(U+'/hr/candidates/'+cand);page.get_by_role('button',name='Shortlist',exact=True).click();page.get_by_role('dialog').get_by_role('button',name='OK').click();page.wait_for_timeout(800)
 page.get_by_role('button',name='Schedule interview',exact=True).click();d=page.get_by_role('dialog');d.wait_for()
 d.get_by_label('Date & time',exact=True).fill((datetime.now()+timedelta(days=1)).strftime('%Y-%m-%dT10:30'));choose('Interviewer','Farhan',dialog=True);d.get_by_role('button',name='Schedule').click();d.wait_for(state='hidden')
 login('line.met');page.goto(U+'/hr/recruitment?tab=mine');page.get_by_text('DEMO Anita '+TAG).first.wait_for()
 c=req('/candidates/'+cand);assert 'expectedCtc' not in c and c['rounds'][0]['canRecord'],c
 page.goto(U+'/hr/candidates/'+cand);page.get_by_role('button',name='Record result').click();d=page.get_by_role('dialog');d.wait_for()
 d.get_by_label('Score (0–10)').fill('8');d.get_by_label('Feedback').fill('DEMO strong on PSC box girders');d.get_by_role('button',name='Record').click();d.wait_for(state='hidden')
 login('hr.admin');c=req('/candidates/'+cand)
 req('/candidates/'+cand,{'expectedVersion':c['version'],'offerDesignation':'Engineer (Structures)','offerGrade':'E2','offerCtc':'880000','offerBasic':'30000','joiningDate':str(TODAY+timedelta(days=15))},method='PATCH')
 page.goto(U+'/hr/candidates/'+cand);act('Send offer for approval')
 login('hr.head');page.goto(U+'/hr/candidates/'+cand);act('Approve offer');assert req('/candidates/'+cand)['stage']=='offer'
 login('hr.admin')
 for st in ['offer_accepted','joined']:c=req('/candidates/'+cand);req(f'/candidates/{cand}/stage',{'expectedVersion':c['version'],'stage':st})
 page.goto(U+'/hr/candidates/'+cand);page.get_by_role('button',name='Create employee').click();page.wait_for_url(lambda u:'/hr/employees/' in u);new_emp=rid()
 again=req(f'/candidates/{cand}/convert',{});assert again['employee']['id']==new_emp and not again['created'],again
 # HR-01 exit (API) → reporting manager → HR head in the UI; access closes after the last working day.
 ex=req('/employee-exits',{'employeeId':eid,'exitType':'resignation','resignationDate':str(TODAY),'effectiveDate':str(TODAY+timedelta(days=25)),'reason':'DEMO higher studies'},201)
 assert ex['noticeShortfallDays']==5;go('employee-exits',ex,'submit')
 login('pm.sky');page.goto(U+'/hr/exits/'+ex['id']);act('Approve')
 login('hr.head');page.goto(U+'/hr/exits/'+ex['id']);act('Approve');assert req('/employees/'+eid)['status']=='notice'
 # Every register renders; no horizontal overflow.
 login('hr.admin')
 for vw in [360,1440]:
  page.set_viewport_size({'width':vw,'height':900})
  for path in ['/hr/employees','/hr/changes','/hr/exits','/hr/documents','/hr/transfers','/hr/recruitment','/hr/recruitment?tab=candidates','/hr/candidates/import',
               f'/hr/employees/{eid}',f'/hr/changes/{cid}',f'/hr/documents/{dc["id"]}',f'/hr/transfers/{tr["id"]}',f'/hr/vacancies/{vid}',f'/hr/candidates/{cand}',f'/hr/exits/{ex["id"]}','/hr/employees/new']:
   page.goto(U+path);page.wait_for_timeout(900);ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_').replace('?','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('hr journey ok',TAG)
