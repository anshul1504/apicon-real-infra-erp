"""Module overview pages: every module root (/procurement, /projects, … /accounts) opens its overview (not the roadmap page) for a
user who has the module, with screen tiles (no SRS / phase / roadmap labels; a module without screens says coming soon), without JS errors / 5xx. Screenshots in /tmp/bridgelink-modules."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-modules');OUT.mkdir(exist_ok=True)
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');out={}\nfor name in ['mgmt','accountant']:\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173'
ROOTS=['/procurement','/vendors','/projects','/contracts','/quality','/sales','/accounts','/hr','/labour','/assets','/plant','/reports','/helpdesk']
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(20000);errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 for who in ['mgmt','accountant']:
  page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[who])
  for path in ROOTS:
   page.goto(U+path);page.wait_for_load_state('networkidle');page.wait_for_timeout(500)
   body=page.locator('main, .ant-layout-content').first.inner_text()
   if page.url.rstrip('/')==U or 'have access to this module' in body: print('skip '+who.ljust(12)+path+' (module not granted → home)');continue
   tiles=page.locator('.module-tile').count()
   soon='coming soon' in body
   ok='on the way' not in body and 'Something went wrong' not in body and (tiles>0 or soon) and 'SRS' not in body and 'Phase ' not in body and 'roadmap' not in body
   page.screenshot(path=str(OUT/f'{who}{path.replace("/","_")}.png'),full_page=True)
   print(('ok   ' if ok else 'FAIL ')+who.ljust(12)+path+f'  tiles={tiles}');assert ok,(who,path,body[:300])
 b.close()
print('errors',errors);print('5xx',failures);assert not errors and not failures
print('Module pages check OK')
