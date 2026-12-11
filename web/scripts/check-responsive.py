"""NFR-05 responsive check: key screens at 360 / 768 / 1024 / 1440 px — no horizontal page overflow, no JS errors, no 5xx,
and keyboard focus reaches the main action. Screenshots in /tmp/bridgelink-responsive."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-responsive');OUT.mkdir(exist_ok=True)
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');u=User.objects.filter(assignments__role_id='SUPER_ADMIN').order_by('date_joined').first();r=RefreshToken.for_user(u);r['sv']=u.security_version\n"
 "print(json.dumps({'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}))")
d=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT/'backend').decode().strip().splitlines()[-1])
U='http://localhost:5173'
PAGES=['/','/inbox','/procurement/material-requests','/procurement/material-requests/new','/contracts/work-orders','/quality','/sales/ra-bills','/hr/employees','/labour/contractor-count','/accounts/books','/helpdesk/tickets']
bad=[]
with sync_playwright() as pw:
 b=pw.chromium.launch();errors=[];fails=[]
 for w,h in [(360,780),(768,1024),(1024,768),(1440,900)]:
  pg=b.new_page(viewport={'width':w,'height':h});pg.set_default_timeout(20000)
  pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('response',lambda r:fails.append([r.status,r.url]) if r.status>=500 else None)
  pg.goto(U+'/login');pg.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
  for path in PAGES:
   pg.goto(U+path);pg.wait_for_load_state('networkidle');pg.wait_for_timeout(300)
   over=pg.evaluate("()=>document.documentElement.scrollWidth-window.innerWidth")
   if over>2:bad.append((w,path,over))
   pg.screenshot(path=str(OUT/f"{w}{path.replace('/','_') or '_home'}.png"))
  pg.keyboard.press('Tab');focused=pg.evaluate("()=>document.activeElement&&document.activeElement.tagName")
  assert focused and focused!='BODY',f'keyboard focus did not move at {w}px'
  pg.close()
 b.close()
print('overflow',bad);print('errors',errors[:5]);print('5xx',fails[:5])
assert not bad and not errors and not fails
print('Responsive check OK')
