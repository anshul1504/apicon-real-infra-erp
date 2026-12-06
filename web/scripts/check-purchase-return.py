"""PR-08 role journey against the seeded LOCAL demo stack.
Creates a 0.25-unit supplier return, posts a real demo stock exit and reconciles a synthetic credit note.
Requires existing rejected GRN stock, Python Playwright and pypdf. Screenshots/PDF stay in /tmp.
"""
import subprocess,json,re,uuid
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
OUT=Path('/tmp/bridgelink-pr08');OUT.mkdir(exist_ok=True)
ROOT=Path(__file__).resolve().parents[2]
RUN_ID=uuid.uuid4().hex[:8].upper()
with sync_playwright() as p:
 browser=p.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(15000)
 errors=[];failures=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 def login(user):
  script="import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(user)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;print(json.dumps({'access':str(r.access_token)}))"
  token=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
  page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>localStorage.setItem("bs.access",d.access)',token)
  return token['access']
 def choose(label,match):
  page.get_by_label(label,exact=True).click();page.wait_for_timeout(300)
  page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=match).first.click();page.wait_for_timeout(200)
 def shot(name):
  page.wait_for_timeout(450);page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
 login('store.sky');page.goto('http://localhost:5173/procurement/returns/new');choose('Supplier','Western')
 page.get_by_label('GRN batch / stock condition',exact=True).click();page.wait_for_timeout(350)
 page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text='rejected').first.click()
 page.get_by_label('Return quantity (base UOM)',exact=True).fill('0.25');page.get_by_label('Return reason',exact=True).fill('Demo: QA-rejected steel returned against heat certificate findings')
 page.get_by_role('button',name='Save & reserve stock',exact=True).click();page.wait_for_url(re.compile(r'/returns/[0-9a-f-]+$'));return_url=page.url
 page.get_by_role('button',name='Submit for approval').click();page.get_by_text('In Review',exact=True).wait_for();shot('store-return')
 login('proc.approver');page.goto(return_url);page.get_by_role('button',name='Approve',exact=True).click();page.get_by_text('Approved',exact=True).first.wait_for();shot('purchase-approval')
 login('store.sky');page.goto(return_url);page.get_by_role('button',name='Create outward pass',exact=True).click()
 page.get_by_label('Vehicle registration',exact=True).fill('MH04PR0801');page.get_by_label('Driver name / identity',exact=True).fill('Demo Return Driver');page.get_by_label('Return challan / dispatch docket',exact=True).fill('DEMO-RTN-'+RUN_ID)
 page.get_by_role('button',name='Issue outward pass',exact=True).click();page.wait_for_url(re.compile(r'/passes/[0-9a-f-]+$'));pass_url=page.url;pass_id=pass_url.split('/')[-1];shot('outward-pass')
 # Print route keeps a one-page pass, with no browser URL/date/footer artifacts.
 page.add_init_script('window.print=()=>{}');page.goto('http://localhost:5173/print/return-pass/'+pass_id);page.locator('.return-pass-document').wait_for();page.evaluate('document.fonts.ready')
 page.pdf(path=str(OUT/'outward-pass.pdf'),prefer_css_page_size=True,print_background=True,display_header_footer=True)
 pdf=PdfReader(OUT/'outward-pass.pdf');assert len(pdf.pages)==1,len(pdf.pages)
 assert '/print/' not in pdf.pages[0].extract_text()
 login('gate.sky');page.goto(pass_url);page.get_by_role('button',name='Upload attachment').click();page.locator('input[type=file]').set_input_files(str(OUT/'outward-pass.png'))
 page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url(pass_url)
 page.get_by_label('Observed vehicle registration',exact=True).fill('MH04 PR 0801');page.get_by_label('Observed driver name / identity',exact=True).fill('Demo Return Driver');page.get_by_label('Gate verification findings',exact=True).fill('Demo: outward batch, weight, vehicle and driver matched; proof retained')
 page.get_by_role('button',name='Verify & post gate exit',exact=True).click();page.get_by_text('Consumed',exact=True).wait_for();shot('gate-dispatched')
 token=login('accounts');page.goto(return_url);page.get_by_role('link',name='Open vendor credit case',exact=True).click();page.wait_for_url(re.compile(r'/credits/[0-9a-f-]+$'));credit_url=page.url;credit_id=credit_url.split('/')[-1]
 d=page.request.get('http://localhost:5173/api/v1/purchase-return-credits/'+credit_id,headers={'Authorization':'Bearer '+token}).json()
 page.get_by_label('Vendor credit note number',exact=True).fill('DEMO-CN-'+RUN_ID);page.get_by_label('Credit note date',exact=True).fill(__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('Asia/Kolkata')).strftime('%Y-%m-%d'));page.get_by_label('Credit note date',exact=True).press('Tab');page.get_by_label('Credit amount (₹)',exact=True).fill(d['expectedAmount'])
 page.get_by_role('button',name='Save credit note',exact=True).click();page.get_by_text('Vendor credit note saved',exact=True).wait_for();page.wait_for_timeout(400);page.get_by_role('button',name='Submit for approval').click();page.get_by_text('In Review',exact=True).wait_for();shot('accounts-credit')
 login('finance.checker');page.goto(credit_url);page.get_by_role('button',name='Approve',exact=True).click();page.get_by_text('Reconciled',exact=True).first.wait_for();shot('finance-reconciled')
 views=0
 for user,paths in [('store.sky',['/procurement/returns',return_url.split(':5173')[1],pass_url.split(':5173')[1]]),('accounts',['/procurement/returns?tab=credits',credit_url.split(':5173')[1]]),('gate.sky',['/procurement/returns?tab=passes'])]:
  login(user)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for i,path in enumerate(paths):
    page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(450)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(user,path,width)
    shot(f'{user}-{width}-{i}');views+=1
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'roles':['STORE_KEEPER','PROCUREMENT_APPROVER','GATE_OPERATOR','AP_AR_MAKER','FINANCE_CHECKER'],'responsiveViews':views,'passPdfPages':len(pdf.pages),'returnUrl':return_url,'creditUrl':credit_url,'pageErrors':errors,'serverErrors':failures}));browser.close()
