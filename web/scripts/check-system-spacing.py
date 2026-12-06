"""Read-only shared spacing audit; fixtures and tokens stay in local memory /tmp."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-spacing');OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page();page.set_default_timeout(15000);errors=[];failures=[];views=0;dimensions=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 script="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username='superadmin');r=RefreshToken.for_user(u);r['sv']=u.security_version;p=Project.objects.get(code='SKY');print(json.dumps({'access':str(r.access_token),'ctx':{'e':str(p.entity_id),'p':str(p.pk)}}))"
 token=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
 page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>{localStorage.setItem("bs.access",d.access);localStorage.setItem("bs.context",JSON.stringify(d.ctx));}',token)
 paths=['/procurement/gate-pass','/procurement/gate-pass/new','/settings/company','/settings/users','/settings/users/new','/settings/projects','/settings/items','/settings/warehouses','/settings/approvals','/profile','/profile/edit','/accounts/journals']
 for width in [1440,768,360]:
  page.set_viewport_size({'width':width,'height':1000})
  for path in paths:
   page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(400)
   assert not page.get_by_text('Something went wrong',exact=True).count(),path
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(path,width)
   if path=='/procurement/gate-pass' and width==1440:
    head=page.locator('.page-head').bounding_box();cards=page.locator('.register-overview').bounding_box()
    assert cards['y']-head['y']-head['height']<=16,(head,cards)
    assert cards['height']<=110,cards
    assert not page.locator('.ant-pagination').is_visible()
    dimensions.append({'headerHeight':head['height'],'summaryHeight':cards['height'],'sectionGap':cards['y']-head['y']-head['height']})
   page.screenshot(path=str(OUT/(path.replace('/','-')+f'-{width}.png')),full_page=True);views+=1
 pdfs={}
 for resource,route,selector in [('purchase-orders','po','.po-doc'),('gate-passes','gate-pass','.gate-pass-document')]:
  rows=page.request.get('http://localhost:5173/api/v1/'+resource,headers={'Authorization':'Bearer '+token['access']}).json().get('items',[])
  if rows:
   page.goto('http://localhost:5173/print/'+route+'/'+rows[0]['id']);page.locator(selector).wait_for();page.evaluate('document.fonts.ready')
   path=OUT/(route+'.pdf');page.pdf(path=str(path),prefer_css_page_size=True,print_background=True,display_header_footer=True)
   pdf=PdfReader(path);assert len(pdf.pages)==1,(route,len(pdf.pages));assert '/print/' not in pdf.pages[0].extract_text();pdfs[route]=len(pdf.pages)
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'viewsChecked':views,'gateRegisterDensity':dimensions,'printPdfPages':pdfs,'pageErrors':errors,'serverErrors':failures}));b.close()
