"""Read-only document UI audit. Requires the seeded local stack and Python Playwright.
Run: python web/scripts/check-document-workspaces.py
Screenshots go to /tmp/bridgelink-ui; session tokens stay in memory.
"""
import os,json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
Path("/tmp/bridgelink-ui").mkdir(parents=True,exist_ok=True)
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
 browser=p.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(12000);errors=[];failures=[];checked=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append({'url':r.url,'status':r.status}) if r.status>=500 and '/api/' in r.url else None)
 def login(user):
  page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()')
  script="import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(user)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;print(json.dumps({'access':str(r.access_token)}))"
  output=subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True)
  d=json.loads(output.strip().splitlines()[-1])
  page.evaluate('(d)=>localStorage.setItem("bs.access",d.access)',d);return d['access']
 def fetch(path,token):
  res=page.request.get('http://localhost:5173/api/v1/'+path,headers={'Authorization':'Bearer '+token});return res.json()
 def check(path,width,name):
  page.set_viewport_size({'width':width,'height':1000});page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(650)
  assert not page.get_by_text('Something went wrong',exact=True).count(),path
  overflow=page.evaluate('document.documentElement.scrollWidth>innerWidth+1')
  assert not overflow,(path,width,page.evaluate('document.documentElement.scrollWidth'))
  if width==1440:
   for metric in page.locator('.overview-card').all():
    assert metric.bounding_box()['height']<=145,(path,'summary height',metric.bounding_box())
  page.screenshot(path=f'/tmp/bridgelink-ui/{name}-{width}.png',full_page=True);checked.append([path,width])
  if '/purchase-orders/' in path:
   assert page.locator('.po-document-sheet .po-doc').count()==1
   page.get_by_role('tab',name='Order details & history',exact=True).click();page.get_by_text('Vendor & delivery information',exact=True).wait_for();page.screenshot(path=f'/tmp/bridgelink-ui/{name}-information-{width}.png',full_page=True);checked.append([path+'#information',width])
 token=login('buyer');contexts=fetch('contexts',token)['items'];entity=next(e for e in contexts if any(p['code']=='SKY' for p in e['projects']));project=next(p for p in entity['projects'] if p['code']=='SKY');page.evaluate('(c)=>localStorage.setItem("bs.context",JSON.stringify(c))',{'e':entity['id'],'p':project['id'],'s':project['sites'][0]['id']});pages=[]
 for api,route in [('purchase-orders','purchase-orders'),('material-requests','material-requests'),('indents','indents'),('rfqs','rfqs')]:
  rows=fetch(api,token).get('items',[]);pages.append('/procurement/'+route)
  if rows:pages.append('/procurement/'+route+'/'+rows[0]['id'])
 pages.append('/procurement/comparison')
 awards=fetch('awards',token).get('items',[])
 if awards:pages.append('/procurement/rfqs/'+awards[0]['rfq']['id']+'/award')
 for path in pages:
  for width in [1440,768,360]:check(path,width,'buyer-'+path.split('/')[-1])
 # Summary links and search actually filter the PO register.
 page.goto('http://localhost:5173/procurement/purchase-orders');page.get_by_label('Search purchase order register',exact=True).fill('NO-MATCH-UI-AUDIT');page.get_by_text('No purchase orders match these filters',exact=True).wait_for();page.get_by_label('Search purchase order register',exact=True).fill('')
 for user,apis in [('vendor.admin',[('vendors','/vendors/list')]),('store.sky',[('gate-entries','/procurement/grn/gate'),('goods-receipts','/procurement/grn'),('stock-lots','/procurement/warehousing/lots'),('stock-adjustments','/procurement/warehousing/adjustments'),('material-issues','/procurement/issues'),('material-returns','/procurement/issues/returns')]),('qa.sky',[('raw-material-qc','/procurement/quality-check')])]:
  token=login(user)
  roots=set()
  for api,route in apis:
   root='/procurement/warehousing' if '/warehousing' in route else '/procurement/grn' if '/grn' in route else '/procurement/issues' if '/issues' in route else route
   if root not in roots:
    for width in [1440,360]:check(root,width,user+'-'+api+'-register')
    roots.add(root)
   rows=fetch(api,token).get('items',[])
   if rows:
    for width in [1440,360]:check(route+'/'+rows[0]['id'],width,user+'-'+api+'-detail')
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'viewsChecked':len(checked),'pageErrors':errors,'serverErrors':failures,'checks':checked}));browser.close()
