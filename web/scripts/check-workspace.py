"""Local role audit of live dashboard and module overview. Images stay under /tmp."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-workspace');OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page();page.set_default_timeout(15000);errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 def login(actor):
  script="import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(actor)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;print(json.dumps({'access':str(r.access_token)}))"
  token=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
  page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>localStorage.setItem("bs.access",d.access)',token)
 views=0
 for actor in ['store.sky','checker.sky','buyer','eng.sky','superadmin','store.met']:
  login(actor)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for name,path in [('modules','/'),('dashboard','/dashboard')]:
    page.goto('http://localhost:5173'+path);page.locator('.ln-hello' if name=='modules' else '.page-head').wait_for();page.wait_for_timeout(450)
    assert not page.locator('vite-error-overlay').count()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,path,width)
    if name=='dashboard':
     if width==1440:
      head=page.locator('.page-head').bounding_box();summary=page.locator('.register-overview').bounding_box()
      assert summary['y']-head['y']-head['height']<=20, (actor,head,summary)
      assert page.locator('.overview-card').first.bounding_box()['height']<=150
      assert not page.locator('.module-navigation').count()
     assert page.get_by_text('Recently updated documents',exact=True).count()==1
     if actor=='checker.sky':assert not page.get_by_role('link',name='New material transfer',exact=True).count()
    page.screenshot(path=str(OUT/f'{actor}-{name}-{width}.png'),full_page=True);views+=1
  if actor=='store.sky':
   page.goto('http://localhost:5173/');page.get_by_placeholder('Find a module…').fill('Procurement');page.locator('.ln-tile').filter(has_text='Procurement & Stores').click();page.wait_for_url('**/procurement/material-requests')
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'roles':6,'responsiveViews':views,'pageErrors':errors,'serverErrors':failures}));b.close()
