"""HR-02 website link, live journey: HR shows a vacancy on the website -> it is listed on the careers page -> a visitor applies with a
resume -> HR sees the candidate, resume and alert in BridgeLink. Needs the ERP (5173/8000) and the website (8100) running locally
with the same careers key. Demo users only; the vacancy is closed at the end. Usage: check-careers.py <output folder>"""
import json,subprocess,sys,uuid
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path(sys.argv[1]);OUT.mkdir(exist_ok=True);U='http://localhost:5173';W='http://localhost:8100/careers/'
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');out={}\nfor name in ['hr.admin','line.sky']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT,stderr=subprocess.DEVNULL).decode().strip().splitlines()[-1])
PDF=b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"
TAG=uuid.uuid4().hex[:5];MAIL=f'demo.{TAG}@example.com'
with sync_playwright() as pw:
 b=pw.chromium.launch();erp=b.new_page(viewport={'width':1440,'height':900});erp.set_default_timeout(20000);err=[]
 erp.on('pageerror',lambda e:err.append(str(e)[:150]))
 def req(who,path,body=None):
  r=erp.request.fetch(U+'/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+ids[who]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.ok,(path,r.status,r.text()[:500]);return r.json()
 def go(who,v,action,note=''):return req(who,f'/vacancies/{v["id"]}/transitions',{'expectedVersion':req(who,f'/vacancies/{v["id"]}')['version'],'action':action,'note':note})
 vs=[]
 for t,about,n in (('Site engineer, suspension bridge','You will run cable and deck work at a suspension bridge site and report to the project manager.\nWhat you will do:\n- Lead cable erection and deck fixing\n- Check levels, bolts and welds with the quality team\n- Keep daily site records\nWe offer:\n- Stay at site and travel cost\n- Health cover',2),('Structural detailer (Tekla)','',1)):
  v=req('line.sky','/vacancies',{'entityId':ids['line.sky']['e'],'projectId':ids['line.sky']['p'],'title':t,'designation':'DEMO '+t[:40],'positions':n,'minExperience':3,'qualification':'B.E. or Diploma in Civil','websiteText':about});vs.append(v)
  go('line.sky',v,'submit');go('hr.admin',v,'approve')
 erp.goto(U+'/login');erp.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids['hr.admin'])
 erp.goto(f'{U}/hr/vacancies/{vs[0]["id"]}');erp.get_by_role('button',name='Show on website').click();erp.get_by_role('button',name='Confirm').click();erp.get_by_text('Shown on the Careers page').wait_for();erp.wait_for_timeout(1500);erp.screenshot(path=str(OUT/'vacancy.png'))
 go('hr.admin',vs[1],'publish')
 site=b.new_page(viewport={'width':1440,'height':900});site.on('pageerror',lambda e:err.append('site '+str(e)[:150]))
 for _ in range(30):  # the website keeps the list for two minutes
  site.goto(W);
  if site.locator('.ap-jobs article').count()>=2:break
  site.wait_for_timeout(5000)
 print('jobs on website',site.locator('.ap-jobs h3').all_inner_texts())
 def full(pg,name):
  h=pg.evaluate('document.body.scrollHeight')
  for y in range(0,h,600):pg.evaluate(f'scrollTo(0,{y})');pg.wait_for_timeout(120)
  pg.evaluate('scrollTo(0,0)');pg.wait_for_timeout(300);pg.screenshot(path=str(OUT/name),full_page=True)
 full(site,'careers_1440.png')
 for w in (280,320,390,600,768,1024,1200,1920,3840):
  m=b.new_page(viewport={'width':w,'height':900});m.goto(W);x=m.evaluate('document.documentElement.scrollWidth-innerWidth')
  if x>0:print('OVERFLOW',w,x)
  if w==390:full(m,'careers_390.png')
  m.close()
 want='Site engineer, suspension bridge';site.locator('.ap-jobs article',has_text=want).get_by_role('link',name='View and apply').first.click();site.locator('.ap-job__facts').wait_for();print('job page',site.url)
 full(site,'job_1440.png');job=site.url
 for w in (280,390,768,1024,1920):
  m=b.new_page(viewport={'width':w,'height':900});m.goto(job);x=m.evaluate('document.documentElement.scrollWidth-innerWidth')
  if x>0:print('OVERFLOW job',w,x)
  if w==390:full(m,'job_390.png')
  m.close()
 assert site.request.get(W+'old-name-'+job.rstrip('/')[-8:]+'/').url==job;print('closed job goes to',site.request.get(W+'x-00000000/').url)
 site.click('.js-enquiry [type=submit]');site.wait_for_timeout(1500);print('errors',site.locator('.ap-form__err').all_inner_texts());site.locator('.ap-formcard').screenshot(path=str(OUT/'errors.png'))
 site.fill('#j-name','Demo Applicant '+TAG);site.fill('#j-number','+91 98765 '+str(int(TAG,16)%90000+10000));site.fill('#j-email',MAIL);site.fill('#j-exp','4.5');site.fill('#j-message','Worked on two cable bridges.')
 site.set_input_files('#j-resume',{'name':'my resume.pdf','mimeType':'application/pdf','buffer':PDF});print('file shown',site.locator('.js-file').inner_text())
 site.click('.js-enquiry [type=submit]');site.locator('.ap-form__msg.is-ok').wait_for();print('website says',site.locator('.ap-form__msg').inner_text(),'| file reset',site.locator('.js-file').inner_text())
 c=req('hr.admin','/candidates?search='+MAIL)['items'];c=[x for x in c if x['email']==MAIL];assert len(c)==1,c
 print('in BridgeLink',c[0]['documentNo'],c[0]['name'],c[0]['mobile'],c[0]['experienceYears'],c[0]['source'],'|',c[0]['vacancy']['title'],'| wanted',want)
 erp.goto(f'{U}/hr/candidates/{c[0]["id"]}');erp.get_by_role('tab',name='Resume & offer letter').click();erp.wait_for_timeout(2500);erp.screenshot(path=str(OUT/'candidate.png'),full_page=True)
 erp.goto(U+'/hr/recruitment?tab=candidates');erp.wait_for_timeout(2500);erp.screenshot(path=str(OUT/'candidates.png'))
 for v in vs:go('hr.admin',v,'close','Demo check finished')
 print('page errors',err)
