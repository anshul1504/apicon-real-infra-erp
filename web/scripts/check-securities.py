"""Local bank-security maker/checker journey, immutable renewal terms and seven-role responsive audit."""
import json,re,subprocess,time
from pathlib import Path
from datetime import datetime,timedelta,timezone
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-securities');OUT.mkdir(exist_ok=True)
subprocess.run(['docker','compose','exec','-T','backend','python','manage.py','seed_demo','--no-demo-transactions'],cwd=ROOT,check=True,capture_output=True)
script="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['accounts','finance.checker','pm.sky','auditor','planner.sky','contracts.sky','mgmt']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(20000);errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  d=identities[name];page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
 def req(path,body=None):
  return page.evaluate("async d=>{const r=await fetch('/api/v1'+d.path,{method:d.body?'POST':'GET',headers:{Authorization:'Bearer '+localStorage.getItem('bs.access'),'Content-Type':'application/json',...d.body?{'Idempotency-Key':crypto.randomUUID()}:{}},body:d.body?JSON.stringify(d.body):undefined});const j=await r.json();if(!r.ok)throw Error(JSON.stringify(j));return j;}",{'path':path,'body':body})
 def confirm(label,note=''):
  page.get_by_role('button',name=label,exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Finance findings').fill(note);modal.get_by_role('button',name='OK',exact=True).click();modal.wait_for(state='hidden')
 def upload(base):
  page.get_by_role('button',name='Upload').click();page.locator('input[type=file]').set_input_files(str(OUT/'bank-proof.png'));page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url('**'+base)
 def source_option(field,text):
  page.get_by_label(field,exact=True).click();page.get_by_title(text,exact=True).click()
 login('planner.sky');page.goto('http://localhost:5173/projects/tenders');now=datetime.now(timezone(timedelta(hours=5,minutes=30)));today=now.date().isoformat();suffix=str(int(time.time()))
 t=req('/tenders',{'projectId':identities['planner.sky']['p'],'nitNo':'DEMO-SEC-NIT-'+suffix,'authority':'Demo NHAI Bridge Division','title':'Demo bank-security tender',
   'publicationDate':today,'submissionDeadline':(now+timedelta(days=3)).isoformat(),'estimatedValue':'500000','bidValue':'490000','completionDays':365})
 login('accounts');page.goto('http://localhost:5173/projects/securities/new');source_option('Source tender',f"{t['documentNo']} · {t['authority']} · {t['title']}")
 for label,value in [('Bank instrument / remittance reference','DEMO-BG-'+suffix),('Issuing / remitting bank','Demo Corporate Bank'),('Issue / deposit date',today),('Face / deposit amount (₹)','100000'),
   ('Validity expiry date',(now+timedelta(days=5)).date().isoformat()),('Claim deadline',(now+timedelta(days=35)).date().isoformat()),('Original document custodian','Corporate treasury safe')]:page.get_by_label(label,exact=True).fill(value)
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/securities/[0-9a-f-]{36}$'));sid=page.url.split('/')[-1];base='/projects/securities/'+sid;page.locator('.doc-stats').wait_for();page.screenshot(path=str(OUT/'bank-proof.png'));upload(base);confirm('Submit for finance')
 login('finance.checker');page.goto('http://localhost:5173'+base);confirm('Approve','Original guarantee and beneficiary checked')
 subprocess.run(['docker','compose','exec','-T','backend','python','manage.py','shell','-c','from projects.securities import generate_alerts;print(generate_alerts())'],cwd=ROOT,check=True,capture_output=True)
 login('accounts');page.goto('http://localhost:5173'+base);assert req('/contract-securities/'+sid)['heldAmount']=='100000'
 page.get_by_role('link',name='Release',exact=True).click();page.get_by_label('Bank amendment / beneficiary confirmation',exact=True).fill('DEMO-RELEASE-'+suffix);page.get_by_label('Confirmation / amendment date',exact=True).fill(today);page.get_by_label('Confirmed amount (₹)',exact=True).fill('25000');page.get_by_label('Reason and bank / beneficiary findings',exact=True).fill('Beneficiary confirms partial discharge of original guarantee')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/securities/actions/[0-9a-f-]{36}$'));rid=page.url.split('/')[-1];rbase='/projects/securities/actions/'+rid;page.locator('.doc-stats').wait_for();upload(rbase);confirm('Submit for finance')
 login('finance.checker');page.goto('http://localhost:5173'+rbase);confirm('Approve','Partial discharge confirmed with bank and beneficiary')
 login('accounts');page.goto('http://localhost:5173'+base);assert req('/contract-securities/'+sid)['heldAmount']=='75000'
 page.get_by_role('link',name='Renewal',exact=True).click();page.get_by_label('Bank amendment / beneficiary confirmation',exact=True).fill('DEMO-RENEW-'+suffix);page.get_by_label('Confirmation / amendment date',exact=True).fill(today)
 page.get_by_label('New validity expiry',exact=True).fill((now+timedelta(days=65)).date().isoformat());page.get_by_label('New claim deadline',exact=True).fill((now+timedelta(days=95)).date().isoformat());page.get_by_label('Reason and bank / beneficiary findings',exact=True).fill('Bank extension letter retains remaining guarantee exposure')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/securities/actions/[0-9a-f-]{36}$'));renewid=page.url.split('/')[-1];renewbase='/projects/securities/actions/'+renewid;page.locator('.doc-stats').wait_for();upload(renewbase);confirm('Submit for finance')
 login('finance.checker');page.goto('http://localhost:5173'+renewbase);confirm('Approve','Bank extension and claim cover checked')
 d=req('/contract-securities/'+sid);assert d['heldAmount']=='75000' and d['events'][0]['snapshot']['after']['expiryDate']==(now+timedelta(days=5)).date().isoformat()
 assert d['expiryDate']==(now+timedelta(days=65)).date().isoformat()
 subprocess.run(['docker','compose','exec','-T','backend','python','manage.py','shell','-c','from projects.securities import generate_alerts;print(generate_alerts())'],cwd=ROOT,check=True,capture_output=True)
 views=0
 for actor in identities:
  login(actor)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for name,path in [('register','/projects/securities'),('instrument',base),('release',rbase),('alerts','/projects/securities?tab=alerts')]:
    page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(200)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,width,path)
    if name=='instrument':assert 'SEC/APC/' in page.title(),page.title()
    if name=='release':assert 'SECCH/APC/' in page.title(),page.title()
    if actor in ['pm.sky','auditor','mgmt']:assert not page.get_by_role('button',name='Edit draft',exact=True).count()
    page.screenshot(path=str(OUT/f'{actor}-{name}-{width}.png'),full_page=True);views+=1
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'responsiveViews':views,'roles':list(identities),'instrumentId':sid,'releaseId':rid,'renewalId':renewid,'remaining':'75000','pageErrors':errors,'serverErrors':failures}));b.close()
