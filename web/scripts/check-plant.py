"""MC-01–10 live browser journey. JWTs stay in memory; screenshots/PDFs stay in /tmp."""
import json,subprocess,uuid
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-plant');OUT.mkdir(exist_ok=True)
NAMES=['plant.sky','pm.sky','operator.sky','eng.sky','maint.checker','store.sky','checker.sky']
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');out={};\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
U='http://localhost:5173';TAG='DM'+uuid.uuid4().hex[:4].upper();TODAY=date.today();NOW=datetime.now(timezone.utc).replace(microsecond=0)
iso=lambda d:d.isoformat()
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='plant.sky';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200,method=None):
  r=page.request.fetch(U+'/api/v1'+path,method=method or ('POST' if body is not None else 'GET'),headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body)
  assert r.status==expected,(path,r.status,r.text()[:1000]);return r.json()
 def go(path,d,action,note='',expected=200,**extra):
  cur=req(f'/{path}/{d["id"]}');return req(f'/{path}/{d["id"]}/transitions',{'expectedVersion':cur['version'],'action':action,'note':note,**extra},expected)
 def shot():page.screenshot(path=str(OUT/'failed-step.png'),full_page=True);print('ALERTS',page.locator('.ant-alert, .ant-form-item-explain').all_inner_texts(),'BUTTONS',page.locator('button:visible').all_inner_texts())
 def choose(lbl,text,dialog=False):
  scope=page.get_by_role('dialog') if dialog else page
  box=scope.get_by_label(lbl,exact=True).filter(visible=True).last
  try:scope.locator('.ant-select').filter(has=box).locator('.ant-select-selector').click()
  except Exception:shot();raise
  opt=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;opt.wait_for();opt.click();page.wait_for_timeout(200)
 def act(label,note=None,fields=()):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
  d=page.get_by_role('dialog');d.wait_for()
  for k,v in fields:d.get_by_label(k,exact=True).fill(v)
  if note:d.get_by_label('Note / reason').fill(note)
  d.get_by_role('button',name='Confirm',exact=True).click()
  try:d.wait_for(state='hidden')
  except Exception:shot();raise
  page.wait_for_timeout(600)
 rid=lambda:page.url.rstrip('/').split('/')[-1].split('?')[0]
 def fill(lbl,v,dialog=False):
  try:(page.get_by_role('dialog') if dialog else page).get_by_label(lbl,exact=True).filter(visible=True).last.fill(v)
  except Exception:shot();raise
 def saved(base):
  try:page.wait_for_url(lambda u:base in u and not u.split('?')[0].rstrip('/').endswith(('/new','/edit')))
  except Exception:shot();raise

 # MC-01/03 register a hired excavator in the UI → PM activates in the UI.
 login('plant.sky');ch=req('/machines/choices');vendor=ch['vendors'][0]
 page.goto(U+'/plant/machines/new?ownership=rented');page.wait_for_timeout(1200)
 fill('Machine code',TAG+'-EX');fill('Machine name','DEMO Tata Hitachi EX210 excavator');fill('Make','Tata Hitachi')
 choose('Hire vendor',vendor['name'][:12]);fill('Hire agreement / WO ref.','DEMO/HIRE/'+TAG);fill('Hire valid from',str(TODAY-timedelta(days=5)));page.keyboard.press('Escape')
 fill('Hire valid to',str(TODAY+timedelta(days=60)));page.keyboard.press('Escape');fill('Hire rate (₹)','2400');fill('Opening meter reading','1500')
 fill('Insurance valid to',str(TODAY+timedelta(days=200)));page.keyboard.press('Escape');fill('Service every (meter units)','250');fill('Service every (days)','90')
 page.get_by_role('button',name='Save draft',exact=True).click();saved('/plant/machines/');mid=rid()
 m=req('/machines/'+mid);assert m['ownership']=='rented' and m['status']=='draft',m
 act('Submit for activation')
 login('pm.sky');page.goto(U+'/plant/machines/'+mid);act('Approve & activate','DEMO hire agreement checked')
 m=req('/machines/'+mid);assert m['status']=='active' and m['availability']=='available',m
 # MC-02 spec (API) verified by plant engineer in UI.
 login('plant.sky');sp=req('/machine-specs',{'machineId':mid,'capacity':'0.9','capacityUnit':'m³ bucket','fuelType':'diesel','tankLitres':'300','fuelNorm':'12','tolerancePct':'20','meterUnit':'hours'},201)
 go('machine-specs',sp,'submit')
 login('maint.checker');page.goto(U+'/plant/specs/'+sp['id']);act('Verify & issue revision');assert req('/machine-specs/'+sp['id'])['status']=='active'
 # MC-04 booking: confirm in UI; overlapping second booking rejected.
 login('plant.sky');st=NOW+timedelta(days=1)
 bk=req('/machine-bookings',{'machineId':mid,'projectId':ids['plant.sky']['p'],'activity':'DEMO P4 pile cap excavation','startAt':iso(st),'endAt':iso(st+timedelta(hours=8))},201)
 page.goto(U+'/plant/schedule/'+bk['id']);act('Confirm slot');assert req('/machine-bookings/'+bk['id'])['status']=='confirmed'
 b2=req('/machine-bookings',{'machineId':mid,'projectId':ids['plant.sky']['p'],'activity':'DEMO clash','startAt':iso(st+timedelta(hours=3)),'endAt':iso(st+timedelta(hours=6))},201)
 assert go('machine-bookings',b2,'confirm',expected=409)['code']=='SLOT_OVERLAP';go('machine-bookings',b2,'cancel','DEMO clash released')
 # MC-05 daily log by operator → engineer verifies high consumption with a note.
 login('operator.sky');lg=req('/machine-logs',{'machineId':mid,'logDate':str(TODAY),'startMeter':'1500','endMeter':'1508','fuelLitres':'120','activity':'DEMO excavation'},201)
 assert 'high_consumption' in lg['flags'],lg;go('machine-logs',lg,'submit')
 login('eng.sky');page.goto(U+'/plant/fuel/'+lg['id']);act('Verify log','DEMO hard strata at P4 — accepted');assert req('/machine-logs/'+lg['id'])['status']=='approved'
 # MC-06 breakdown blocks dispatch → operator restores → engineer verifies.
 login('operator.sky');dt=req('/machine-downtime',{'machineId':mid,'fault':'DEMO hydraulic hose burst','cause':'mechanical'},201)
 login('plant.sky');assert req('/machines/'+mid)['availability']=='breakdown';assert go('machine-bookings',bk,'dispatch',expected=409,meter='1508')['code']=='MACHINE_DOWN'
 # MC-08 repair: estimate → PM approves → complete → maint.checker verifies (closes downtime).
 rp=req('/machine-repairs',{'machineId':mid,'downtimeId':dt['id'],'fault':'DEMO replace hydraulic hose','estimateParts':'8000','estimateLabour':'2000'},201)
 go('machine-repairs',rp,'submit');login('pm.sky');go('machine-repairs',rp,'approve')
 login('plant.sky');go('machine-repairs',rp,'start');go('machine-repairs',rp,'complete',workDone='DEMO hose replaced, pressure tested',labourCost='1800',outsidePartsCost='7500',readiness='fit')
 login('maint.checker');page.goto(U+'/plant/repairs/'+rp['id']);act('Verify & close','DEMO trial run 30 min OK')
 assert req('/machine-repairs/'+rp['id'])['status']=='closed' and req('/machine-downtime/'+dt['id'])['status']=='closed' and req('/machines/'+mid)['availability']=='available'
 # MC-07 fuel issue (if an accepted diesel lot exists in SKY).
 login('store.sky');fc=req('/machine-fuel/choices');lots=fc.get('lots') or []
 fid=None
 if lots:
  f=req('/machine-fuel',{'machineId':mid,'lotId':lots[0]['id'],'qty':'1','issueDate':str(TODAY),'receiverId':ids['operator.sky']['u']},201);fid=f['id'];go('machine-fuel',f,'submit')
  login('checker.sky');page.goto(U+'/plant/fuel-issue/'+fid);act('Approve & post issue');assert req('/machine-fuel/'+fid)['status']=='posted'
 else:print('no accepted fuel lot in SKY — fuel posting skipped')
 # MC-09 service against due snapshot.
 login('plant.sky');sc=req('/machine-services/choices?machineId='+mid)
 checklist=[{**x,'result':'ok'} for x in sc.get('checklist',[])]
 sv=req('/machine-services',{'machineId':mid,'serviceType':'DEMO 250-hour service','doneOn':str(TODAY),'meterAtService':'1508','workDone':'DEMO 250 h service','checklist':checklist},201)
 sv=req('/machine-services/'+sv['id'],{'expectedVersion':sv['version'],'checklist':[{**x,'result':'ok'} for x in sv['checklist']]},method='PATCH');go('machine-services',sv,'submit');login('maint.checker');page.goto(U+'/plant/servicing/'+sv['id']);act('Verify service');assert req('/machine-services/'+sv['id'])['status']=='closed'
 # MC-10 work order → PM approves (books slot) → dispatch → close posts one cost.
 login('plant.sky');wbs=req('/machines/wbs?project='+ids['plant.sky']['p'])['items'];wb=wbs[0] if wbs else None
 body={'machineId':mid,'projectId':ids['plant.sky']['p'],'jobType':'operation','activity':'DEMO P5 pile boring support','plannedStart':iso(NOW+timedelta(days=3)),'plannedEnd':iso(NOW+timedelta(days=3,hours=9)),'estQty':'9'}
 if wb:body['wbsId']=wb['id']
 wo=req('/machine-work-orders',body,201);go('machine-work-orders',wo,'submit')
 login('pm.sky');page.goto(U+'/plant/work-orders/'+wo['id']);act('Approve & book slot');w=req('/machine-work-orders/'+wo['id']);assert w['status']=='approved' and w['booking']['status']=='confirmed',w
 login('plant.sky');go('machine-work-orders',wo,'dispatch',meter='1508');w=go('machine-work-orders',wo,'close',actualQty='8.5',otherCharges='1500',chargesNote='DEMO shifting')
 assert w['status']=='closed' and w['costPosted'] and w['cost']=='21900.00',w
 # PDFs
 prints=[(f'/print/machine-card/{mid}','plant.sky','MACHINE HISTORY CARD'),(f'/print/machine-logbook/{mid}','plant.sky','MACHINE LOGBOOK'),(f'/print/machine-repair/{rp["id"]}','plant.sky','MACHINE REPAIR JOB CARD'),
         (f'/print/machine-service/{sv["id"]}','plant.sky','MACHINE SERVICE REPORT'),(f'/print/machine-wo/{wo["id"]}','plant.sky','MACHINE WORK ORDER')]+([(f'/print/machine-fuel/{fid}','store.sky','FUEL ISSUE SLIP')] if fid else [])
 for path,who,expect in prints:
  login(who);page.goto(U+path);page.locator('.print-doc').wait_for();page.wait_for_timeout(800)
  name=path.split('/')[2];page.pdf(path=str(OUT/f'{name}.pdf'),format='A4',landscape='logbook' in path,print_background=True)
  txt=''.join(p.extract_text() for p in PdfReader(str(OUT/f'{name}.pdf')).pages).replace(' ','').replace('\n','')
  assert expect.replace(' ','') in txt,(path,txt[:300])
 # Every register renders; no horizontal overflow.
 login('plant.sky')
 for vw in [360,1440]:
  page.set_viewport_size({'width':vw,'height':900})
  for path in ['/plant/machines','/plant/types','/plant/heavy-lift','/plant/specs','/plant/schedule','/plant/work-orders','/plant/fuel-issue','/plant/fuel','/plant/downtime','/plant/repairs','/plant/servicing',
               f'/plant/machines/{mid}',f'/plant/work-orders/{wo["id"]}',f'/plant/repairs/{rp["id"]}',f'/plant/downtime/{dt["id"]}']:
   page.goto(U+path);page.wait_for_timeout(900);ov=page.evaluate('document.documentElement.scrollWidth-window.innerWidth');assert ov<=1,(vw,path,ov)
   page.screenshot(path=str(OUT/f"{vw}{path.replace('/','_')}.png"),full_page=True)
 b.close()
 assert not errors,errors;assert not failures,failures
print('plant journey ok',TAG)
