"""AC-03..07 / 09..12, ⭐ TDS / project P&L, TL-01 live browser check: every payments, statements, tax, forecast and Tally page
opens per role without JS errors / 5xx; the accountant prepares a signed P&L snapshot from the P&L screen, creates a DEMO forecast
scenario and a Tally batch and opens their detail pages. Run check-accounts.py first (it creates the `accountant` login).
Screenshots in /tmp/bridgelink-accounts-reports."""
import json,subprocess,uuid,datetime
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-accounts-reports');OUT.mkdir(exist_ok=True)
NAMES=['accountant','finance.checker','accounts','mgmt']
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY')\nout={}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';E=ids['accountant']['e'];T=datetime.date.today()
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='accountant';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=(200,201)):
  h={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.fetch(U+'/api/v1'+path,method='POST' if body is not None else 'GET',headers=h,data=body)
  assert r.status in expected,(path,r.status,r.text()[:800]);return r.json()
 def shot(n):page.screenshot(path=str(OUT/f'{n}.png'),full_page=True)
 def visit(who,path):
  n=len(errors)+len(failures);page.goto(U+path);page.wait_for_load_state('networkidle');page.wait_for_timeout(600)
  body=page.locator('main, .ant-layout-content').first.inner_text();bad='Something went wrong' in body
  shot((who+path).replace('/','_'));print(('FAIL ' if bad or len(errors)+len(failures)>n else 'ok   ')+who.ljust(16)+path);assert not bad,(who,path,body[:300])
 login('accountant')
 # P&L → prepare signed snapshot from the screen
 page.goto(U+'/accounts/pnl');page.get_by_role('button',name='Prepare signed snapshot').click();page.wait_for_url(lambda u:'/accounts/statements/' in u);page.get_by_text('History').first.wait_for();shot('statement-draft')
 st=page.url.rstrip('/').split('/')[-1]
 fc=req('/cash-forecasts',{'entityId':E,'name':'DEMO — Q4 cash plan','kind':'base','actualCutoff':str(T),'horizonStart':str(T.replace(day=1)),'horizonMonths':6,'assumptions':'DEMO: NHAI pays RA bills 45 days after certification'})
 fc=req(f"/cash-forecasts/{fc['id']}/import-drivers",{'expectedVersion':fc['version']})
 last_end=T.replace(day=1)-datetime.timedelta(days=1)
 tb=req('/tally-exports',{'entityId':E,'periodStart':str(last_end.replace(day=1)),'periodEnd':str(last_end),'note':'DEMO batch'})
 PAGES={'accountant':['/accounts','/accounts/customer-payments','/accounts/customer-payments/new','/accounts/vendor-payments','/accounts/vendor-payments/new','/accounts/bank-reco',
   '/accounts/expenses','/accounts/pnl','/accounts/project-pnl','/accounts/balance-sheet','/accounts/cash-flow','/accounts/statements',f'/accounts/statements/{st}',
   '/accounts/gst','/accounts/tds','/accounts/forecasts',f"/accounts/forecasts/{fc['id']}",'/accounts/tally','/accounts/tally/mappings',f"/accounts/tally/{tb['id']}"],
  'finance.checker':['/accounts/vendor-payments','/accounts/bank-reco','/accounts/statements',f'/accounts/statements/{st}','/accounts/gst','/accounts/tally',f"/accounts/tally/{tb['id']}"],
  'accounts':['/accounts/customer-payments','/accounts/vendor-payments','/accounts/pnl','/accounts/expenses'],
  'mgmt':['/accounts/pnl','/accounts/balance-sheet','/accounts/cash-flow','/accounts/project-pnl','/accounts/forecasts','/accounts/tally']}
 for who,paths in PAGES.items():
  login(who)
  for path in paths: visit(who,path)
 b.close()
print('errors',errors);print('5xx',failures);assert not errors and not failures
print('Accounts reports browser check OK')
