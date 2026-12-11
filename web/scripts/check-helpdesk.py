"""⭐ IT helpdesk browser check: header “Report issue” raises a ticket (page / module / device auto-attached), ticket detail with
reply, desk, access requests, system health and SLA pages render without JS errors / 5xx. Screenshots in /tmp/bridgelink-helpdesk."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-helpdesk');OUT.mkdir(exist_ok=True)
code=("import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken\n"
 "p=Project.objects.get(code='SKY');u=User.objects.filter(assignments__role_id='SUPER_ADMIN').order_by('date_joined').first();r=RefreshToken.for_user(u);r['sv']=u.security_version\n"
 "print(json.dumps({'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}))")
d=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT/'backend').decode().strip().splitlines()[-1])
U='http://localhost:5173'
with sync_playwright() as pw:
 b=pw.chromium.launch();pg=b.new_page(viewport={'width':1440,'height':950});pg.set_default_timeout(20000);errors=[];fails=[]
 pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('response',lambda r:fails.append([r.status,r.url]) if r.status>=500 else None)
 pg.goto(U+'/login');pg.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d)
 pg.goto(U+'/procurement/material-requests');pg.wait_for_load_state('networkidle')
 pg.get_by_label('Report issue').click();pg.wait_for_selector('.ant-modal-content')
 pg.get_by_label('What went wrong?').fill('Browser check: MR list filter does not clear');pg.get_by_label('Details (what you did, what you expected)').fill('Cleared filter, list stayed filtered')
 pg.screenshot(path=str(OUT/'report.png'));pg.get_by_role('button',name='Send to IT').click()
 pg.wait_for_selector('text=raised');pg.get_by_text('Open',exact=True).last.click();pg.wait_for_url('**/helpdesk/tickets/*');pg.wait_for_selector('text=What happened')
 body=pg.locator('main, .ant-layout-content').first.inner_text();assert 'MR list filter' in body,body[:400]
 pg.get_by_role('tab',name='Context').click();pg.wait_for_timeout(300);ctx=pg.locator('.ant-tabs-tabpane-active').inner_text()
 assert '/procurement/material-requests' in ctx and 'procurement' in ctx,ctx[:400];pg.screenshot(path=str(OUT/'ticket.png'),full_page=True)
 pg.get_by_role('button',name='Withdraw').click();pg.get_by_label('Reason').fill('Automated browser check ticket');pg.locator('.ant-modal').get_by_role('button',name='Confirm').click();pg.wait_for_selector('text=Ticket updated')  # leave no open test ticket
 for path,want in [('/helpdesk','Tickets'),('/helpdesk/tickets','Ticket register'),('/helpdesk/access','Access requests'),('/helpdesk/health','Background queue'),('/helpdesk/sla','First response')]:
  pg.goto(U+path);pg.wait_for_load_state('networkidle');pg.wait_for_timeout(400);t=pg.locator('main, .ant-layout-content').first.inner_text()
  ok=want.lower() in t.lower() and 'Something went wrong' not in t;pg.screenshot(path=str(OUT/(path.strip('/').replace('/','_')+'.png')),full_page=True);print(('ok   ' if ok else 'FAIL ')+path);assert ok,t[:300]
 b.close()
print('errors',errors);print('5xx',fails);assert not errors and not fails
print('Helpdesk browser check OK')
