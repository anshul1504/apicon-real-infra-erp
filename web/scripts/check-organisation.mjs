import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
const root=fileURLToPath(new URL('../../',import.meta.url));
const session=JSON.parse(execFileSync('docker',['compose','exec','-T','backend','python','manage.py','shell','-c',"import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='superadmin'); e=User.objects.get(username='eng.sky'); r=RefreshToken.for_user(u); r['sv']=u.security_version; print(json.dumps({'id':str(u.pk),'engineer':str(e.pk),'access':str(r.access_token),'refresh':str(r)}))"],{cwd:root,encoding:'utf8'}).trim().split('\n').at(-1));
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{for(const width of [360,768,1440]){
 const page=await browser.newPage({viewport:{width,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://localhost:5173/login');await page.evaluate(t=>{localStorage.setItem('bs.access',t.access);localStorage.setItem('bs.refresh',t.refresh);},session);
 for(const path of ['/settings/company?tab=projects','/settings/company?tab=documents','/settings/company/documents/new','/profile','/profile/edit']){
  await page.goto('http://localhost:5173'+path);await page.waitForLoadState('networkidle');
  assert(!await page.getByText('Could not load organisation setup',{exact:true}).count());
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${width}: overflow ${path}`);
  if(path.endsWith('documents/new')){await page.getByLabel('Document title',{exact:true}).waitFor();await page.locator('input[type=file]').setInputFiles({name:'company.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.4 example')});assert.equal(await page.getByLabel('Document title',{exact:true}).inputValue(),'company');}
  if(path==='/profile/edit'){await page.getByLabel('First name',{exact:true}).waitFor();assert(await page.locator('input[type=file]').count());}
  await page.screenshot({path:`/tmp/bridgelink-org-${width}-${path.split('?').at(-1).replaceAll('/','_').replaceAll('=','-')}.png`,fullPage:true});
 }
 assert.deepEqual(errors,[]);console.log(`PASS organisation/documents/profile ${width}px: project workspace, library, upload selection, profile and photo controls, no overflow/errors`);await page.close();
}}finally{await browser.close();}
