"""PR-13 local demo: 0.05-unit authorised transfer exit and separate destination entry.
Creates real synthetic local demo movements; no tokens, passwords or screenshots enter git.
Requires Docker backend, accepted SKY stock, Python Playwright and pypdf.
"""
import json,re,subprocess,uuid
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-pr13');OUT.mkdir(exist_ok=True);RUN=uuid.uuid4().hex[:8].upper()
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(18000);errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 and '/api/' in r.url else None)
 def token(actor):
  script="import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;u=User.objects.get(username="+repr(actor)+");r=RefreshToken.for_user(u);r['sv']=u.security_version;print(json.dumps({'access':str(r.access_token)}))"
  return json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',script],cwd=ROOT,text=True).strip().splitlines()[-1])
 def login(actor):
  t=token(actor);page.goto('http://localhost:5173/login');page.evaluate('localStorage.clear()');page.evaluate('(d)=>localStorage.setItem("bs.access",d.access)',t);return t['access']
 def command(actor,path,data=None):
  headers={'Authorization':'Bearer '+token(actor)['access'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.post('http://localhost:5173/api/v1'+path,headers=headers,data=data) if data is not None else page.request.get('http://localhost:5173/api/v1'+path,headers=headers)
  assert r.status<300,(path,r.status,r.text());return r.json()
 def shot(name):page.wait_for_timeout(450);page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
 def choose(label,match):
  e=page.get_by_label(label,exact=True);e.click();e.fill(match);page.wait_for_timeout(200);page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=match).first.click()
 def upload(url):
  page.get_by_role('button',name='Upload attachment').click();page.locator('input[type=file]').set_input_files(str(OUT/'outward-draft.png'));page.get_by_role('button',name='Upload',exact=True).click();page.wait_for_url(url);page.wait_for_timeout(400)
 # Prepare a checker-approved transfer; all pass creation / authorisation / guard checks use the UI.
 sources=command('store.sky','/material-transfers/sources');lot=next(x for x in sources['items'] if float(x['available'])>=.05)
 dest=next(x for x in sources['destinations'] if x['label'].startswith('MET'))
 t=command('store.sky','/material-transfers',{'destinationBinId':dest['id'],'reason':'Demo PR-13 gate-authorised load '+RUN,'lines':[{'lotId':lot['lotId'],'qty':'0.05'}]})
 t=command('store.sky',f"/material-transfers/{t['id']}/transitions",{'expectedVersion':t['version'],'action':'submit'})
 t=command('checker.sky',f"/material-transfers/{t['id']}/transitions",{'expectedVersion':t['version'],'action':'approve','note':'Demo transfer release for gate acceptance audit'})
 urls=[]
 for direction,maker,checker,guard in [('outward','store.sky','checker.sky','gate.sky'),('inward','store.met','checker.met','gate.met')]:
  login(maker);page.goto('http://localhost:5173/procurement/gate-pass/new');choose('Authorised source movement',t['documentNo'])
  if direction=='outward':page.get_by_label('Vehicle registration',exact=True).fill('MH04GTP1301')
  page.get_by_label('Driver name',exact=True).fill('Demo Gate Driver');page.get_by_label('Driver ID reference (last 4 / permit)',exact=True).fill('DL-LAST-1301');page.get_by_label('Movement challan / docket',exact=True).fill('DEMO-GTP-'+RUN)
  page.get_by_label('Movement purpose / handling instructions',exact=True).fill('Demo physical '+direction+' movement; verify vehicle, driver and authorised load')
  page.get_by_role('button',name='Save gate pass draft',exact=True).click();page.wait_for_url(re.compile(r'/gate-pass/[0-9a-f-]+$'));url=page.url;urls.append(url);pid=url.split('/')[-1]
  shot(direction+'-draft');page.get_by_role('button',name='Submit for approval',exact=True).click();page.get_by_text('In Review',exact=True).first.wait_for()
  login(checker);page.goto(url);page.get_by_label('Gate pass decision note',exact=True).fill('Vehicle and source transaction independently checked');page.get_by_role('button',name='Approve & activate',exact=True).click();page.get_by_text('Active',exact=True).first.wait_for();shot(direction+'-authorised')
  login(guard);page.goto(url);upload(url)
  page.get_by_label('Observed vehicle',exact=True).fill('MH04 GTP 1301');page.get_by_label('Observed driver name',exact=True).fill('Demo Gate Driver');page.get_by_label('Observed driver ID reference',exact=True).fill('DL-LAST-1301');page.get_by_label('Observed direction',exact=True).click();page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text='Inward entry' if direction=='inward' else 'Outward exit').click()
  page.get_by_label('Gate verification findings',exact=True).fill('Demo: physical load, vehicle, driver ID, direction and validity checked with evidence')
  page.get_by_role('button',name='Verify & record '+('entry' if direction=='inward' else 'exit'),exact=True).click();page.get_by_text('Consumed',exact=True).first.wait_for();shot(direction+'-consumed')
  page.goto('http://localhost:5173/print/gate-pass/'+pid);page.locator('.gate-pass-document').wait_for();page.evaluate('document.fonts.ready');page.pdf(path=str(OUT/(direction+'-pass.pdf')),prefer_css_page_size=True,print_background=True,display_header_footer=True)
  pdf=PdfReader(OUT/(direction+'-pass.pdf'));assert len(pdf.pages)==1;assert '/print/' not in pdf.pages[0].extract_text()
 views=0
 for actor,url in [('store.sky',urls[0]),('checker.sky',urls[0]),('gate.sky',urls[0]),('store.met',urls[1]),('checker.met',urls[1]),('gate.met',urls[1])]:
  login(actor)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for n,path in [('register','http://localhost:5173/procurement/gate-pass'),('detail',url)]:
    page.goto(path);page.locator('.page-head').wait_for();page.wait_for_timeout(400)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(actor,path,width)
    shot(f'{actor}-{width}-{n}');views+=1
 assert not errors,errors
 assert not failures,failures
 print(json.dumps({'roles':6,'responsiveViews':views,'passPdfPages':1,'outwardUrl':urls[0],'inwardUrl':urls[1],'pageErrors':errors,'serverErrors':failures}));b.close()
