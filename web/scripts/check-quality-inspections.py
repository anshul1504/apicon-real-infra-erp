"""QC01–04 role/responsive browser journey. Run at repo root with Playwright/Pillow; JWTs stay in memory."""
import base64,io,json,subprocess,uuid
from datetime import datetime,timezone
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
BASE='http://localhost:5173';OUT=Path('/tmp/bridgelink-quality');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');o={};\nfor n in ['qa.sky','qa.lead','eng.sky','pm.sky','planner.sky','auditor','superadmin']:\n u=User.objects.get(username=n);r=RefreshToken.for_user(u);r['sv']=u.security_version;o[n]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk),'u':str(u.pk)}\nprint(json.dumps(o))"
users=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code]));failures=[];views=0
with sync_playwright() as pw:
 browser=pw.chromium.launch();page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:failures.append(str(e)))
 def auth(name):
  page.goto(BASE+'/login');page.evaluate("d=>{localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",users[name])
 def call(name,path,method='get',body=None):
  headers={'Authorization':'Bearer '+users[name]['token'],'Idempotency-Key':str(uuid.uuid4())}
  r=getattr(page.request,method)(BASE+'/api/v1'+path,headers=headers,**({'data':body} if body is not None else {}));assert r.ok,(path,r.status,r.text());return r.json()
 def decision(name,path,d,action,note=''):
  fresh=call(name,path+'/'+d['id']);return call(name,path+'/'+d['id']+'/transitions','post',{'expectedVersion':fresh['version'],'action':action,'note':note})
 def modal_action(name,note=''):
  page.get_by_role('button',name=name,exact=True).click();modal=page.get_by_role('dialog');modal.wait_for()
  if note:modal.get_by_label('Reason / review note').fill(note)
  modal.get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(600)
 def option(label,text):
  page.get_by_label(label,exact=True).click(force=True);page.locator('.ant-select-dropdown:visible').get_by_text(text,exact=True).click()
 def upload(d,name):
  b=io.BytesIO();Image.new('RGB',(28,28),'#465aa3').save(b,format='PNG');h={'Authorization':'Bearer '+users['qa.sky']['token']}
  r=page.request.post(BASE+'/api/v1/files/uploads',headers=h,multipart={'entityId':d['entityId'],'ownerType':'quality.inspection','ownerId':d['id'],'docType':'photo','operationId':str(uuid.uuid4()),'file':{'name':name,'mimeType':'image/png','buffer':b.getvalue()}});assert r.ok,r.text();f=r.json()
  call('qa.sky','/files/'+f['id']+'/complete','post',{'expectedVersion':f['version'],'checksum':f['checksum']});return f
 tag='BROWSER QC '+uuid.uuid4().hex[:8];today=datetime.now(timezone.utc).astimezone().date().isoformat()
 template=call('qa.sky','/quality-templates','post',{'projectId':users['qa.sky']['p'],'title':tag,'items':[{'id':'surface','question':'Verify pier shuttering alignment','mandatory':True,'severity':'critical','blockCompletion':True,'raiseSnag':True}],'escalationStages':[{'trigger':'critical','afterHours':0,'recipientId':users['qa.lead']['u']}]})
 decision('qa.sky','/quality-templates',template,'submit');template=decision('qa.lead','/quality-templates',template,'approve')
 auth('qa.sky');page.goto(BASE+'/quality/checklists/new');page.get_by_role('heading',name='New activity inspection').wait_for();option('Approved checklist',tag+' · revision 0');page.get_by_label('Location / chainage',exact=True).fill('Browser pier P1');page.get_by_label('Inspection date',exact=True).fill(today)
 with page.expect_response(lambda r:'/api/v1/quality-inspections' in r.url and r.request.method=='POST') as result:page.get_by_role('button',name='Save draft',exact=True).click()
 d=result.value.json();assert result.value.status==201,d;page.wait_for_url('**/quality/checklists/'+d['id']);page.get_by_role('button',name='Save inspection responses').wait_for()
 option('Result · surface','Fail');page.get_by_label('Response remark',exact=True).fill('Rectify alignment before completion');page.get_by_role('button',name='Save inspection responses').click();page.wait_for_timeout(400);modal_action('Submit')
 assert page.get_by_role('dialog').is_visible();assert 'photo' in page.get_by_role('dialog').inner_text().lower() or page.locator('.ant-alert').count()>0;page.get_by_role('dialog').get_by_role('button',name='Close',exact=True).click()
 assert call('qa.sky','/quality-inspections/'+d['id'])['status']=='draft'
 f=upload(d,'pier-before.png');page.reload();page.get_by_role('button',name='Save inspection responses').wait_for();option('Evidence photos · surface','pier-before.png · rev 1');page.get_by_label('Photo capture time (timezone included)',exact=True).fill(datetime.now(timezone.utc).isoformat());page.get_by_role('button',name='Save inspection responses').click();page.wait_for_timeout(400);modal_action('Submit');page.get_by_role('dialog').wait_for(state='hidden')
 auth('qa.lead');page.goto(BASE+'/quality/checklists/'+d['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();modal_action('Approve','Mandatory failure and rectification required');page.get_by_role('dialog').wait_for(state='hidden')
 assert call('qa.lead','/quality-inspections/'+d['id'])['blocking']
 auth('qa.sky');page.goto(BASE+'/quality/checklists/'+d['id']);page.get_by_role('button',name='Reinspect',exact=True).wait_for();modal_action('Reinspect','Alignment rectified and ready for reinspection');page.get_by_role('dialog').wait_for(state='hidden')
 page.get_by_role('button',name='Save inspection responses').wait_for();option('Result · surface','Pass');page.get_by_label('Response remark',exact=True).fill('Aligned and independently rechecked');page.get_by_role('button',name='Save inspection responses').click();page.wait_for_timeout(400);modal_action('Submit');page.get_by_role('dialog').wait_for(state='hidden')
 auth('qa.lead');page.goto(BASE+'/quality/checklists/'+d['id']);page.get_by_role('button',name='Approve',exact=True).wait_for();modal_action('Approve','Reinspection passed');page.get_by_role('dialog').wait_for(state='hidden')
 final=call('qa.lead','/quality-inspections/'+d['id']);assert not final['blocking'] and len(final['revisions'])==2 and final['revisions'][0]['snapshot']['responses'][0]['photos'][0]['checksum']==f['checksum']
 for role in users:
  auth(role)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for path in ['/quality/checklists','/quality/checklists/'+d['id'],'/quality/escalations','/quality/versions/'+d['id']]:
    page.goto(BASE+path);page.wait_for_timeout(450);assert not page.get_by_text('Not found',exact=True).count(),(role,path);assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+2'),(role,width,path)
    page.screenshot(path=str(OUT/f'{role}-{width}-{path.split("/")[-1]}.png'),full_page=True);views+=1
 auth('superadmin');page.set_viewport_size({'width':1440,'height':1000})
 for kind in ['inspections','versions']:
  page.goto(BASE+'/print/quality/'+kind+'/'+d['id']);page.locator('.po-doc').wait_for();page.pdf(path=str(OUT/f'{kind}.pdf'),format='A4',print_background=True,display_header_footer=True)
 assert not failures,failures
 print(json.dumps({'views':views,'inspectionId':d['id'],'exactPriorPhotoRetained':True,'pdfs':2,'errors':failures}));browser.close()
