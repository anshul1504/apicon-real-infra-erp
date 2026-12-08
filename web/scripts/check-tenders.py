"""Local tender -> bid -> award -> agreement journey; credentials and artifacts stay under /tmp."""
import json,subprocess,time,re
from pathlib import Path
from datetime import datetime,timedelta,timezone
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-tenders');OUT.mkdir(exist_ok=True)
script="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in ['planner.sky','pm.sky','auditor','finance.checker']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))"
subprocess.run(['docker','compose','exec','-T','backend','python','manage.py','seed_demo','--no-demo-transactions'],cwd=ROOT,check=True,capture_output=True)
identities=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(20000);errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  d=identities[name];page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
 def req(path,body=None):
  return page.evaluate("async d=>{const r=await fetch('/api/v1'+d.path,{method:d.body?'POST':'GET',headers:{Authorization:'Bearer '+localStorage.getItem('bs.access'),'Content-Type':'application/json'},body:d.body?JSON.stringify(d.body):undefined});const j=await r.json();if(!r.ok)throw Error(JSON.stringify(j));return j;}",{'path':path,'body':body})
 def confirm(label):
  page.get_by_role('button',name=label,exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.get_by_role('dialog').wait_for(state='hidden')
 def upload(base):
  page.get_by_role('button',name='Upload').click();page.locator('input[type=file]').set_input_files(str(OUT/'evidence.png'));page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url('**'+base)
 login('planner.sky');page.goto('http://localhost:5173/projects/tenders/new');page.get_by_label('NIT / tender number',exact=True).fill('DEMO-NIT-'+str(int(time.time())))
 page.get_by_label('Client / issuing authority',exact=True).fill('NHAI Demo Bridge Division');page.get_by_label('Work / bridge package title',exact=True).fill('Demo river bridge foundations package')
 now=datetime.now(timezone(timedelta(hours=5,minutes=30)));today=now.date().isoformat()
 for label,value in [('NIT publication date',today),('Bid deadline (IST)',(now+timedelta(days=3)).strftime('%Y-%m-%dT%H:%M')),('Estimated value (₹)','500000'),('Proposed bid value (₹)','490000'),('Completion duration (days)','365')]:page.get_by_label(label,exact=True).fill(value)
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/projects/tenders/[0-9a-f-]{36}$'));tid=page.url.split('/')[-1];base='/projects/tenders/'+tid;page.locator('.doc-stats').wait_for()
 page.screenshot(path=str(OUT/'evidence.png'));upload(base);confirm('Submit for approval')
 login('pm.sky');page.goto('http://localhost:5173'+base);confirm('Approve')
 login('planner.sky');page.goto('http://localhost:5173'+base);d=req('/tenders/'+tid)
 assert d['status']=='approved';assert not d['permissions']['edit']
 page.get_by_role('button',name='Record bid submission',exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Portal acknowledgement number',exact=True).fill('DEMO-PORTAL-ACK')
 modal.get_by_label('Actual submitted time (IST)',exact=True).fill(now.strftime('%Y-%m-%dT%H:%M'));modal.get_by_label('Supporting attachment',exact=True).click();page.get_by_title('evidence.png',exact=True).click();modal.get_by_role('button',name='Confirm',exact=True).click();modal.wait_for(state='hidden')
 page.get_by_role('button',name='Record win',exact=True).click();modal=page.get_by_role('dialog');modal.get_by_label('Client result date',exact=True).fill(today);modal.get_by_label('Decision / findings',exact=True).fill('Demo client award notice checked');modal.get_by_label('Supporting attachment',exact=True).click();page.get_by_title('evidence.png',exact=True).click();modal.get_by_role('button',name='Confirm',exact=True).click();modal.wait_for(state='hidden')
 page.get_by_role('link',name='Create LOA / agreement').click();page.get_by_label('LOA number',exact=True).fill('DEMO-LOA-'+tid[:8]);page.get_by_label('Agreement number',exact=True).fill('DEMO-AG-'+tid[:8])
 for label,value in [('LOA date',today),('Agreement date',today),('Contract value (₹)','490000'),('Commencement date',today),('Original completion date',(now+timedelta(days=365)).date().isoformat())]:page.get_by_label(label,exact=True).fill(value)
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url('**/projects/agreements/*');aid=page.url.split('/')[-1];abase='/projects/agreements/'+aid;page.locator('.doc-stats').wait_for();upload(abase);confirm('Submit for approval')
 login('pm.sky');page.goto('http://localhost:5173'+abase);confirm('Approve');assert req('/client-agreements/'+aid)['status']=='approved'
 views=0
 for actor in identities:
  login(actor)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for name,path in [('register','/projects/tenders'),('tender',base),('agreements','/projects/agreements'),('agreement',abase)]:
    page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(200)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,width,path)
    assert not page.locator('vite-error-overlay').count()
    if name=='agreement':assert 'LOA/' in page.title(),page.title()
    if name=='tender':assert 'TND/' in page.title(),page.title()
    if actor!='planner.sky':assert not page.get_by_role('button',name='Edit draft',exact=True).count()
    page.screenshot(path=str(OUT/f'{actor}-{name}-{width}.png'),full_page=True);views+=1
 assert not errors,errors;assert not failures,failures
 print(json.dumps({'responsiveViews':views,'roles':list(identities),'tenderId':tid,'agreementId':aid,'pageErrors':errors,'serverErrors':failures}));b.close()
