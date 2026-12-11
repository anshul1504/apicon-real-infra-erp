"""AC-01/02/08/13 + E2E-07 live browser journey: accountant installs the default chart & draft posting policy and submits it,
finance checker signs it off, module postings sync into the ledger, a DEMO journal is entered in the UI → approved & posted →
reversed, and every accounts page opens per role without JS errors / 5xx. Creates the `accountant` demo login if missing
(no password set — JWTs stay in memory). Screenshots in /tmp/bridgelink-accounts."""
import json,subprocess,uuid
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-accounts');OUT.mkdir(exist_ok=True)
NAMES=['accountant','finance.checker','accounts','mgmt']
code=("import json;from iam.models import User,RoleAssignment;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');org=p.org\n"
 "u,_=User.objects.get_or_create(username='accountant',defaults={'first_name':'Rajesh','last_name':'Iyer','org':org,'email':'accountant@apicon.demo'})\n"
 "RoleAssignment.objects.filter(user=u,role_id='ACCOUNTANT',entity=p.entity,is_revoked=False).exists() or RoleAssignment.objects.create(user=u,role_id='ACCOUNTANT',org=org,entity=p.entity,all_projects=True)\n"
 "out={}\nfor name in "+json.dumps(NAMES)+":\n u=User.objects.get(username=name);r=RefreshToken.for_user(u);r['sv']=u.security_version;out[name]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(out))")
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT).decode().strip().splitlines()[-1])
U='http://localhost:5173';E=ids['accountant']['e']
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000},timezone_id='Asia/Kolkata');page.set_default_timeout(20000);actor='accountant';errors=[];failures=[]
 page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:failures.append([r.status,r.url]) if r.status>=500 else None)
 def login(name):
  global actor
  actor=name;page.goto(U+'/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[name])
 def req(path,body=None,expected=200):
  h={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=page.request.fetch(U+'/api/v1'+path,method='POST' if body is not None else 'GET',headers=h,data=body)
  assert r.status==expected,(path,r.status,r.text()[:800]);return r.json()
 def shot(n='failed-step'):page.screenshot(path=str(OUT/f'{n}.png'),full_page=True)
 def act(label,note=None,dialog_field='Note / reason'):
  try:page.locator('button:visible').filter(has=page.get_by_text(label,exact=True)).first.click()
  except Exception:shot();raise
  d=page.get_by_role('dialog');d.wait_for()
  if note:d.get_by_label(dialog_field).fill(note)
  d.get_by_role('button',name='Confirm',exact=True).click()
  try:d.wait_for(state='hidden')
  except Exception:shot();raise
  page.wait_for_timeout(700)
 def pick(scope,text):
  scope.locator('.ant-select-selector').first.click();page.keyboard.type(text);page.wait_for_timeout(300)
  o=page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=text).first;o.wait_for();o.click();page.wait_for_timeout(150)
 # 1. accountant sets up the books from the UI and submits the draft policy
 login('accountant');page.goto(U+'/accounts');page.get_by_text('Books').first.wait_for();page.wait_for_load_state('networkidle')
 summary=req(f'/ledger?entity={E}')
 if not summary['booksReady']:
  page.get_by_role('button',name='Install default chart & policy').click();page.wait_for_url(lambda u:'/accounts/policy/' in u);shot('policy-draft')
  act('Submit','Default construction map — please sign off')
 elif summary['draftPolicy'] and summary['draftPolicy']['status'] in ('draft','returned'):
  page.goto(U+f"/accounts/policy/{summary['draftPolicy']['id']}");act('Submit','Default construction map — please sign off')
 # 2. finance checker signs it off in the UI
 login('finance.checker');pending=[p for p in req(f'/posting-policies?entity={E}')['items'] if p['status']=='in_review']
 for p in pending:
  page.goto(U+f"/accounts/policy/{p['id']}");page.get_by_role('button',name='Sign off').wait_for();act('Sign off','Reviewed against the chart — approved');shot('policy-signed')
 assert req(f'/ledger?entity={E}')['policy'],'policy not signed'
 page.goto(U+'/accounts/postings');page.get_by_role('button',name='Sync now').click();page.wait_for_timeout(2500);shot('postings')
 ev=req(f'/ledger/events?entity={E}')['items'];print('module postings',len(ev),{s:sum(1 for x in ev if x['status']==s) for s in ('posted','exception','pending')})
 # 3. DEMO journal in the UI: accountant enters → finance approves & posts → finance reverses
 login('accountant');page.goto(U+'/accounts/journals/new');page.get_by_label('Narration').first.wait_for()
 page.get_by_label('Narration').first.fill('DEMO — diesel for DG set at Pier P4 night pour (site imprest)')
 lines=page.locator('.jv-line')
 pick(lines.nth(0),'5900');lines.nth(0).get_by_placeholder('Debit').fill('2360');lines.nth(0).get_by_placeholder('Line narration').fill('DEMO diesel 25 L')
 pick(lines.nth(1),'3410');lines.nth(1).get_by_placeholder('Credit').fill('2360')
 page.get_by_text('Balanced').wait_for();page.get_by_role('button',name='Save draft').click()
 page.wait_for_url(lambda u:'/accounts/journals/' in u and not u.rstrip('/').endswith('/new'));jid=page.url.rstrip('/').split('/')[-1];shot('jv-draft')
 act('Submit')
 login('finance.checker');page.goto(U+f'/accounts/journals/{jid}');page.get_by_role('button',name='Approve & post').wait_for();act('Approve & post','Checked against imprest slip')
 page.get_by_text('Posted').first.wait_for();shot('jv-posted')
 page.get_by_role('button',name='Reverse').click();d=page.get_by_role('dialog');d.get_by_label('Reason').fill('DEMO — charged to the wrong site');d.get_by_role('button',name='Reverse').click()
 page.wait_for_url(lambda u:jid not in u and '/accounts/journals/' in u);page.get_by_text('Reversal of').first.wait_for();shot('jv-reversal')
 assert req(f'/journals/{jid}')['status']=='reversed'
 tb=req(f'/ledger/trial-balance?entity={E}');assert tb['balanced'],tb['totals'];print('trial balance',tb['totals'])
 cash=[r for r in req(f'/gl-accounts?entity={E}&search=3400')['items'] if r['code']=='3400'][0]['id']
 PAGES={'accountant':['/accounts','/accounts/books','/accounts/coa','/accounts/coa/new',f'/accounts/coa/{cash}','/accounts/ledgers','/accounts/policy','/accounts/journals','/accounts/journals/new','/accounts/trial-balance',f'/accounts/ledger/{cash}','/accounts/periods','/accounts/postings'],
  'finance.checker':['/accounts','/accounts/coa','/accounts/journals','/accounts/trial-balance','/accounts/periods','/accounts/postings'],
  'accounts':['/accounts','/accounts/coa','/accounts/trial-balance',f'/accounts/ledger/{cash}'],'mgmt':['/accounts/trial-balance','/accounts/ledgers','/settings/accounts']}
 for who,paths in PAGES.items():
  login(who)
  for path in paths:
   n=len(errors)+len(failures);page.goto(U+path);page.wait_for_load_state('networkidle');page.wait_for_timeout(500)
   body=page.locator('main, .ant-layout-content').first.inner_text();bad='Something went wrong' in body
   shot((who+path).replace('/','_'));print(('FAIL ' if bad or len(errors)+len(failures)>n else 'ok   ')+who.ljust(16)+path+(' → '+page.url.replace(U,'') if path=='/settings/accounts' else ''))
   assert not bad,(who,path,body[:300])
 assert '/accounts/coa' in page.url  # settings › chart of accounts now opens the governed chart
 b.close()
print('errors',errors);print('5xx',failures);assert not errors and not failures
print('Accounts browser check OK')
