"""WK05 private publication/revision and own-contractor file release; synthetic demo records only."""
import io,json,subprocess,uuid
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];OUT=Path('/tmp/bridgelink-contract-documents');OUT.mkdir(exist_ok=True)
code="import json;from iam.models import User;from core.models import Project;from rest_framework_simplejwt.tokens import RefreshToken;p=Project.objects.get(code='SKY');o={};\nfor n in ['contracts.sky','pm.sky','eng.sky','finance.checker','auditor','superadmin']:\n u=User.objects.get(username=n);r=RefreshToken.for_user(u);r['sv']=u.security_version;o[n]={'token':str(r.access_token),'e':str(p.entity_id),'p':str(p.pk)}\nprint(json.dumps(o))"
ids=json.loads(subprocess.check_output(['docker','compose','exec','-T','backend','python','manage.py','shell','-c',code],cwd=ROOT))
with sync_playwright() as pw:
 b=pw.chromium.launch();page=b.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));actor='contracts.sky'
 def login(n):
  global actor
  actor=n;page.goto('http://localhost:5173/login');page.evaluate("d=>{localStorage.clear();localStorage.setItem('bs.access',d.token);localStorage.setItem('bs.context',JSON.stringify({e:d.e,p:d.p}));}",ids[n])
 def req(path,body=None):
  r=page.request.fetch('http://localhost:5173/api/v1'+path,method='POST' if body is not None else 'GET',headers={'Authorization':'Bearer '+ids[actor]['token'],'Idempotency-Key':str(uuid.uuid4())},data=body);assert r.ok,(path,r.status,r.text());return r.json()
 login(actor);wo=next(d for d in req('/work-orders?project='+ids[actor]['p'])['items'] if d['status']=='released')
 d=req('/contract-documents',{'woId':wo['id'],'stage':'contract','title':'DEMO controlled work instructions '+uuid.uuid4().hex[:6]})
 buf=io.BytesIO();Image.new('RGB',(80,80),'white').save(buf,format='PNG')
 r=page.request.post('http://localhost:5173/api/v1/files/uploads',headers={'Authorization':'Bearer '+ids[actor]['token']},multipart={'entityId':d['entityId'],'ownerType':'contracts.contractdocument','ownerId':d['id'],'docType':'contract','operationId':str(uuid.uuid4()),'file':{'name':'demo-instruction.png','mimeType':'image/png','buffer':buf.getvalue()}});assert r.status==201;f=r.json();req('/files/'+f['id']+'/complete',{'expectedVersion':f['version'],'checksum':f['checksum']})
 page.goto('http://localhost:5173/contracts/documents/'+d['id']);page.get_by_role('button',name='Publish',exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(600);d=req('/contract-documents/'+d['id']);assert d['status']=='published' and d['publishedFiles'][0]['checksum']==f['checksum']
 views=0
 for n in ids:
  login(n)
  for width in [360,768,1440]:
   page.set_viewport_size({'width':width,'height':1000})
   for route in ['/contracts/documents','/contracts/documents/'+d['id']]:
    page.goto('http://localhost:5173'+route);page.wait_for_timeout(350);assert not page.get_by_text('Not found',exact=True).count();assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),(n,width,route);views+=1
 login('contracts.sky');page.goto('http://localhost:5173/contracts/documents/'+d['id']);page.get_by_role('button',name='Revise',exact=True).click();page.get_by_label('Reason / publication note').fill('DEMO revise instructions, keep original publication');page.get_by_role('dialog').get_by_role('button',name='Confirm',exact=True).click();page.wait_for_timeout(500);d=req('/contract-documents/'+d['id']);assert d['status']=='draft' and d['history'][0]['files'][0]['checksum']==f['checksum']
 r=page.request.get('http://localhost:5173/api/v1/contract-documents/export?project='+d['projectId'],headers={'Authorization':'Bearer '+ids[actor]['token']});assert r.status==200 and d['documentNo'] in r.text()
 assert not errors,errors;print(json.dumps({'views':views,'documentId':d['id'],'publishedHistoryRetained':True,'errors':errors}));b.close()
