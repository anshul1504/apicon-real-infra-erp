"""Read-only VN-02/VN-06 export/PDF checks. Run from repo root with Playwright installed; JWTs stay in memory."""
import subprocess,json,csv,io
from playwright.sync_api import sync_playwright
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');o={};\nfor n in ['buyer','vendor.admin','qa.lead','finance.checker','auditor','superadmin','pm.met']:\n u=User.objects.get(username=n);r=RefreshToken.for_user(u);r['sv']=u.security_version;o[n]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(o))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code]));exports=0
with sync_playwright() as pw:
 b=pw.chromium.launch();p=b.new_page(viewport={'width':1440,'height':1000})
 for name,d in ids.items():
  headers={'Authorization':'Bearer '+d['token']};qs='entity='+d['e']+'&project='+d['p']
  for mode,endpoint in [('history','/vendor-intelligence'),('analysis','/vendor-intelligence/analysis')]:
   r=p.request.get('http://localhost:5173/api/v1'+endpoint+'?'+qs,headers=headers)
   if name=='pm.met':assert r.status==404;continue
   assert r.status==200,(name,mode,r.status,r.text());data=r.json()
   x=p.request.get('http://localhost:5173/api/v1'+endpoint+'/export?'+qs,headers=headers);assert x.status==200,(name,mode,x.text());rows=list(csv.DictReader(io.StringIO(x.text().lstrip('\ufeff'))));assert len(rows)==len(data['items'])*(5 if mode=='analysis' else 1),(name,mode,len(rows),len(data['items']));exports+=1
   if name=='superadmin':
    p.goto('http://localhost:5173/login');p.evaluate("d=>{localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",d);p.goto('http://localhost:5173/print/vendor-report/'+mode+'?'+qs);p.get_by_role('heading',name='VENDOR LIFECYCLE HISTORY' if mode=='history' else 'VENDOR PERFORMANCE ANALYSIS').wait_for();assert p.locator('.po-co img').count()==1;assert p.get_by_role('button',name='Apply filters').count()==0;p.wait_for_timeout(500);p.pdf(path='/tmp/vendor-'+mode+'.pdf',format='A4',print_background=True,display_header_footer=True)
 print(json.dumps({'exports':exports,'outOfScopeDenied':True,'formalPdfs':2}))
 b.close()
