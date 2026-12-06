"""PR-14 local role audit. Generates immutable reports, never changes physical inventory.
Validates UI drill-down and exact CSV reconciliation; artifacts stay under /tmp.
"""
import csv,io,json,re,subprocess
from decimal import Decimal
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-pr14');OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(18000);errors=[];failures=[];urls={};exports=0
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 def login(actor,project='SKY'):
  script="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(actor)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;p=Project.objects.get(code="+repr(project)+");print(json.dumps({'access':str(r.access_token),'ctx':{'e':str(p.entity_id),'p':str(p.pk)}}))"
  t=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
  page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>{localStorage.setItem("bs.access",d.access);localStorage.setItem("bs.context",JSON.stringify(d.ctx));}',t)
 def shot(name):page.wait_for_timeout(350);page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
 actors=['store.sky','checker.sky','auditor','mgmt','buyer','store.met']
 for actor in actors:
  login(actor,'MET' if actor=='store.met' else 'SKY');page.goto('http://localhost:5173/procurement/stock');page.wait_for_url('**/procurement/stock-statement');page.goto('http://localhost:5173/procurement/stock-statement/new')
  page.get_by_label('As-of date (IST)',exact=True).wait_for();page.get_by_role('button',name='Generate saved snapshot',exact=True).click();page.wait_for_url(re.compile(r'/stock-statement/[0-9a-f-]+$'));url=page.url;urls[actor]=url
  page.get_by_text('Warehouse / batch / condition balances',exact=True).wait_for();shot(actor+'-generated')
  page.get_by_role('button',name='Movements',exact=True).first.click();page.get_by_role('dialog').wait_for();page.locator('.ant-modal .ant-table-tbody .ant-table-row').first.wait_for();shot(actor+'-drill')
  page.get_by_role('button',name='Close',exact=True).click()
  for kind,title in [('balances','Export balances'),('movements','Export movements')]:
   with page.expect_download() as download:page.get_by_role('button',name=title).click()
   file=OUT/f'{actor}-{kind}.csv';download.value.save_as(file);data=list(csv.DictReader(io.StringIO(file.read_text(encoding='utf-8-sig'))));assert data,(actor,kind)
   if kind=='balances':
    for r in data:
     assert Decimal(r['openingQty'])+Decimal(r['inwardQty'])-Decimal(r['outwardQty'])==Decimal(r['closingQty'])
     assert Decimal(r['openingValue'])+Decimal(r['inwardValue'])-Decimal(r['outwardValue'])==Decimal(r['closingValue'])
   exports+=1
 views=0
 for actor in actors:
  login(actor,'MET' if actor=='store.met' else 'SKY')
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for name,path in [('register','http://localhost:5173/procurement/stock-statement'),('detail',urls[actor])]:
    page.goto(path);page.locator('.page-head').wait_for();page.wait_for_timeout(400)
    assert not page.get_by_text('Something went wrong',exact=True).count()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,path,width)
    shot(f'{actor}-{name}-{width}');views+=1
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'roles':actors,'responsiveViews':views,'csvExports':exports,'statementUrl':urls['store.sky'],'pageErrors':errors,'serverErrors':failures}));b.close()
