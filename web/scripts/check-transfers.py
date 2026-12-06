"""PR-09 local demo: real 0.20-unit shipment, 0.18 receipt, 0.02 joint shortage.
Uses scoped demo-role tokens; no passwords, tokens or screenshots are saved in the repository.
Requires local Docker backend/web, accepted source stock, Python Playwright and pypdf.
"""
import json,re,subprocess,uuid
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2]
OUT=Path('/tmp/bridgelink-pr09');OUT.mkdir(exist_ok=True)
RUN=uuid.uuid4().hex[:8].upper()
with sync_playwright() as p:
 browser=p.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(18000)
 errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 def login(user):
  script="import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(user)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;print(json.dumps({'access':str(r.access_token)}))"
  token=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
  page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>localStorage.setItem("bs.access",d.access)',token)
 def choose(label,match):
  element=page.get_by_label(label,exact=True);element.click();element.fill(match);page.wait_for_timeout(200)
  page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=match).first.click()
 def shot(name):
  page.wait_for_timeout(450);page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
 def upload(url,name):
  page.wait_for_timeout(600);page.screenshot(path=str(OUT/('before-upload-'+name+'.png')),full_page=True);page.get_by_role('button',name='Upload attachment').click();page.locator('input[type=file]').set_input_files(str(OUT/'store-reserved.png'))
  page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url(url);page.wait_for_timeout(400)
 login('store.sky');page.goto('http://localhost:5173/procurement/transfers/new')
 choose('Destination project / store bin','MET')
 page.get_by_label('Accepted source batch',exact=True).click();page.wait_for_timeout(300)
 page.locator('.ant-select-dropdown:visible .ant-select-item-option').first.click()
 page.get_by_label('Transfer quantity (source base UOM)',exact=True).fill('0.20')
 page.get_by_label('Transfer reason',exact=True).fill('Demo transfer: pier stock sent to Metro receiving store '+RUN)
 page.get_by_role('button',name='Save & reserve stock',exact=True).click();page.wait_for_url(re.compile(r'/transfers/[0-9a-f-]+$'));url=page.url;tid=url.split('/')[-1]
 shot('store-reserved');page.get_by_role('button',name='Submit for approval',exact=True).click();page.get_by_text('In Review',exact=True).first.wait_for()
 login('checker.sky');page.goto(url);page.get_by_label('Transfer decision note',exact=True).fill('Origin batch and Metro requirement verified')
 page.get_by_role('button',name='Approve',exact=True).click();page.get_by_text('Approved',exact=True).first.wait_for();shot('origin-approved')
 login('store.sky');page.goto(url);upload(url,'shipment')
 page.get_by_role('button',name='Record dispatch',exact=True).click();page.get_by_label('Vehicle registration',exact=True).fill('MH04MTR0901');page.get_by_label('Shipment challan / docket',exact=True).fill('DEMO-MTR-'+RUN);page.get_by_label('Dispatch findings',exact=True).fill('Demo load counted and secured at origin')
 page.get_by_role('button',name='Confirm dispatch',exact=True).click();page.get_by_text('Dispatched',exact=True).first.wait_for();shot('origin-dispatched')
 login('store.met');page.goto(url)
 assert page.get_by_role('button',name='Record dispatch',exact=True).count()==0
 page.get_by_role('button',name='Record actual receipt',exact=True).click();page.get_by_label('Destination receipt reference',exact=True).fill('DEMO-MET-'+RUN)
 page.get_by_label('Actual quantity',exact=True).fill('0.18');page.get_by_label('Count / partial receipt findings',exact=True).fill('Demo: 0.18 arrived, 0.02 missing on actual unload')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/receipts/[0-9a-f-]+$'));receipt_url=page.url;upload(receipt_url,'receiving')
 page.get_by_role('button',name='Submit for approval',exact=True).click();page.get_by_text('In Review',exact=True).first.wait_for();shot('destination-counted')
 login('checker.met');page.goto(receipt_url);page.get_by_label('Transfer review note',exact=True).fill('Destination actual count and received condition checked')
 page.get_by_role('button',name='Approve',exact=True).click();page.get_by_text('Posted',exact=True).first.wait_for();shot('destination-posted')
 login('store.met');page.goto(url);page.get_by_role('button',name='Investigate discrepancy',exact=True).click();page.get_by_label('Unreceived batch',exact=True).click();page.locator('.ant-select-dropdown:visible .ant-select-item-option').first.click();page.get_by_label('Disputed quantity (base UOM)',exact=True).fill('0.02');page.get_by_label('Investigation findings',exact=True).fill('Demo joint shortage report: 0.02 missing during transport; signed evidence attached')
 page.get_by_role('button',name='Save draft',exact=True).click();page.wait_for_url(re.compile(r'/discrepancies/[0-9a-f-]+$'));case_url=page.url;upload(case_url,'investigation')
 page.get_by_role('button',name='Submit for approval',exact=True).click();page.get_by_text('In Review',exact=True).first.wait_for();shot('discrepancy-open')
 for role,note,name in [('checker.sky','Origin dispatch and shortage investigation verified','origin-investigation'),('checker.met','Destination actual receipt and shortage evidence jointly reconciled','destination-reconciled')]:
  login(role);page.goto(case_url);page.get_by_label('Transfer review note',exact=True).fill(note);page.get_by_role('button',name='Approve',exact=True).click();page.wait_for_timeout(650);shot(name)
 page.get_by_text('Posted',exact=True).first.wait_for()
 login('store.sky');page.goto(url);page.get_by_label('Transfer decision note',exact=True).fill('Demo: joint investigation accepted, 0.02 shortage reconciled and transfer closed');page.get_by_role('button',name='Close transfer',exact=True).click();page.get_by_text('Closed',exact=True).first.wait_for();shot('transfer-closed')
 page.goto('http://localhost:5173/print/transfer/'+tid);page.locator('.transfer-document').wait_for();page.evaluate('document.fonts.ready');page.pdf(path=str(OUT/'shipment.pdf'),prefer_css_page_size=True,print_background=True,display_header_footer=True)
 pdf=PdfReader(OUT/'shipment.pdf');assert len(pdf.pages)==1,len(pdf.pages);assert '/print/' not in pdf.pages[0].extract_text()
 views=0
 for actor,paths in [('store.sky',['/procurement/transfers',url.split(':5173')[1]]),('store.met',['/procurement/transfers?tab=receipts',receipt_url.split(':5173')[1],case_url.split(':5173')[1]])]:
  login(actor)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for i,path in enumerate(paths):
    page.goto('http://localhost:5173'+path);page.locator('.page-head').wait_for();page.wait_for_timeout(500)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,path,width)
    shot(f'{actor}-{width}-{i}');views+=1
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'roles':['STORE_KEEPER origin','STORE_CHECKER origin','STORE_KEEPER destination','STORE_CHECKER destination'],'transferUrl':url,'receiptUrl':receipt_url,'discrepancyUrl':case_url,'responsiveViews':views,'pdfPages':len(pdf.pages),'pageErrors':errors,'serverErrors':failures}));browser.close()
