"""AI-03 browser check: Ask Span prepares a material-request draft, the review link opens the normal MR form prefilled
(nothing saved), a tampered link shows an error. The draft is expired afterwards so the dev DB keeps no open draft."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-assistant');OUT.mkdir(exist_ok=True)
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;from assistant import tools\n"
 "u=User.objects.get(username='eng.sky');p=Project.objects.get(code='SKY');r=RefreshToken.for_user(u);r['sv']=u.security_version\n"
 "d=tools.call(u,'prepare_draft',{'type':'material_request','context':{'projectCode':'SKY'},'fields':{'needBy':'tomorrow','purpose':'Browser check draft','lines':[{'item':'CEM-OPC53','qty':20,'wbs':'1.1'}]}})\n"
 "l=tools.call(u,'create_review_link',{'draftId':d['draftId'],'version':1})\n"
 "print(json.dumps({'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'link':l['link'],'draft':d['draftId']}))")
sh=lambda c:subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',c],cwd=ROOT/'backend').decode().strip().splitlines()[-1]
d=json.loads(sh(code))
U='http://localhost:5173'
try:
 with sync_playwright() as pw:
  b=pw.chromium.launch();pg=b.new_page(viewport={'width':1440,'height':950});pg.set_default_timeout(20000);errors=[];fails=[]
  pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('response',lambda r:fails.append([r.status,r.url]) if r.status>=500 else None)
  pg.goto(U+'/login');pg.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
  pg.goto(U+d['link']);pg.wait_for_selector('text=Prepared by Ask Span');pg.wait_for_timeout(800)
  body=pg.locator('main, .ant-layout-content').first.inner_text()
  assert 'Cement OPC 53' in body and 'SKY' in body,body[:600]
  assert pg.locator('input[value="Browser check draft"]').count()==1
  pg.screenshot(path=str(OUT/'draft-form.png'),full_page=True)
  pg.goto(U+d['link']+'x');pg.wait_for_timeout(1500)
  t=pg.locator('main, .ant-layout-content').first.inner_text();assert 'not valid' in t,t[:300];pg.screenshot(path=str(OUT/'bad-link.png'))
  b.close()
 print('errors',errors);print('5xx',fails);assert not errors and not fails
 print('Assistant draft browser check OK')
finally:
 sh(f"from assistant.models import AssistantDraft;print(AssistantDraft.objects.filter(pk='{d['draft']}').update(status='expired'))")
