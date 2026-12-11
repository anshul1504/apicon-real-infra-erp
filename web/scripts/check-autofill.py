"""AUTO-01..05 browser check: MR default/voice source tags + templates, DPR copy-previous / voice controls, snag voice,
worker import dry-run dialog, data-entry metrics page. Nothing is saved; metric rows written by this check are removed."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-autofill');OUT.mkdir(exist_ok=True)
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "def t(n):\n u=User.objects.get(username=n);r=RefreshToken.for_user(u);r['sv']=u.security_version;return str(r.access_token)\n"
 "p=Project.objects.get(code='SKY');from autofill.models import FormSession\n"
 "print(json.dumps({'eng':t('eng.sky'),'lab':t('labour.sky'),'adm':t('admin'),'sa':t('superadmin'),'e':str(p.entity_id),'p':str(p.pk),'n':FormSession.objects.count()}))")
sh=lambda c:subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',c],cwd=ROOT/'backend').decode().strip().splitlines()[-1]
d=json.loads(sh(code))
U='http://localhost:5173'
try:
 with sync_playwright() as pw:
  b=pw.chromium.launch();pg=b.new_page(viewport={'width':1440,'height':950});pg.set_default_timeout(20000);errors=[];fails=[]
  pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('response',lambda r:fails.append([r.status,r.url]) if r.status>=500 else None)
  def login(tok):
   pg.goto(U+'/login');pg.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.t);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",{'t':tok,'e':d['e'],'p':d['p']})
  main=lambda:pg.locator('main, .ant-layout-content').first.inner_text()
  login(d['eng'])
  pg.goto(U+'/procurement/material-requests/new');pg.wait_for_selector('text=New material request');pg.wait_for_timeout(1200)
  assert pg.locator('.src-tag:has-text("Default")').count()>=1,'default tag missing'
  pg.get_by_role('button',name='Speak / type').click()
  pg.get_by_label('What to record').fill('Kal 20 bag cement OPC aur 2 ton sariya 12mm 1.1 ke liye')
  pg.get_by_role('button',name='Fill form').click();pg.wait_for_timeout(1500)
  t=main();assert 'Cement OPC 53' in t and 'TMT Bar Fe500D 12mm' in t,t[:800]
  assert pg.locator('.src-tag:has-text("Voice")').count()>=3,pg.locator('.src-tag').all_inner_texts()
  pg.screenshot(path=str(OUT/'mr-voice.png'),full_page=True)
  pg.get_by_role('button',name='Templates').click();pg.wait_for_selector('text=Save current as template');pg.keyboard.press('Escape')
  pg.goto(U+'/projects/dpr/new');pg.wait_for_timeout(2000);t=main()
  assert 'Copy' in t and 'Speak / type' in t and 'Templates' in t,t[:500];pg.screenshot(path=str(OUT/'dpr.png'),full_page=True)
  pg.goto(U+'/quality/snags/new');pg.wait_for_selector('text=New snag')
  pg.get_by_role('button',name='Speak / type').click()
  pg.get_by_label('What to record').fill('Honeycombing on P3 pier cap, urgent. Cover blocks missing.')
  pg.get_by_role('button',name='Fill form').click();pg.wait_for_timeout(1500)
  assert pg.locator('input[value="P3 pier cap"]').count()==1;assert pg.locator('.src-tag:has-text("Voice")').count()>=3
  pg.screenshot(path=str(OUT/'snag-voice.png'),full_page=True)
  login(d['lab']);pg.goto(U+'/labour/master');pg.get_by_role('button',name='Import workers').click()
  pg.wait_for_selector('text=Download template');pg.screenshot(path=str(OUT/'import.png'));pg.keyboard.press('Escape')
  login(d['adm']);pg.goto(U+'/settings/data-entry');pg.wait_for_selector('text=Top field workflows');pg.wait_for_timeout(1000)
  t=main();assert 'Material request' in t and 'Daily progress report' in t and '< 60 s' in t,t[:600];pg.screenshot(path=str(OUT/'metrics.png'),full_page=True)
  login(d['sa']);pg.goto(U+'/settings/items');pg.wait_for_timeout(1500);assert pg.get_by_role('button',name='Import items').count()==1
  b.close()
 print('errors',errors);print('5xx',fails);assert not errors and not fails
 print('Autofill browser check OK')
finally:
 print(sh(f"from autofill.models import FormSession,RecentSelection;ids=list(FormSession.objects.order_by('created_at').values_list('pk',flat=True)[{d['n']}:]);print(FormSession.objects.filter(pk__in=ids).delete()[0])"))
