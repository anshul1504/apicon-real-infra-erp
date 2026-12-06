import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
const root=fileURLToPath(new URL('../../',import.meta.url));
const session=JSON.parse(execFileSync('docker',['compose','exec','-T','backend','python','manage.py','shell','-c',"import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='superadmin'); e=User.objects.get(username='eng.sky'); r=RefreshToken.for_user(u); r['sv']=u.security_version; print(json.dumps({'id':str(u.pk),'engineer':str(e.pk),'access':str(r.access_token),'refresh':str(r)}))"],{cwd:root,encoding:'utf8'}).trim().split('\n').at(-1));
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{for(const width of [360,768,1440]){const page=await browser.newPage({viewport:{width,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto('http://localhost:5173/login');await page.evaluate(t=>{localStorage.setItem('bs.access',t.access);localStorage.setItem('bs.refresh',t.refresh);},session);
for(const kind of ['items','categories','uoms','conversions','warehouses','bins','wbs','accounts','numbering','approvals','qr']){
 const root=['categories','uoms','conversions'].includes(kind)?'items':kind==='bins'?'warehouses':kind;const path='/settings/'+root+(root===kind?'':'/'+kind);
 await page.goto('http://localhost:5173'+path);await page.waitForLoadState('networkidle');assert.equal(await page.locator('.foundation-summary').count(),1,kind);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),kind+' list overflow');
 await page.getByRole('button',{name:/Create /}).last().click();await page.waitForURL(/new$/);await page.waitForLoadState('networkidle');assert.equal(await page.locator('form.record-editor').count(),1,kind+' create form');assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),kind+' form overflow');
 if(kind==='approvals'){await page.getByRole('button',{name:'Add stage'}).click();assert.equal(await page.locator('.foundation-stage').count(),2);await page.getByRole('button',{name:'Remove stage 2'}).click();}
 const rows=await page.evaluate(async kind=>{const r=await fetch('/api/v1/settings/foundation/'+kind,{headers:{Authorization:'Bearer '+localStorage.getItem('bs.access')}});return (await r.json()).items;},kind);
 if(rows.length){for(const suffix of ['', '/edit','/delete']){await page.goto('http://localhost:5173'+path+'/'+rows[0].id+suffix);await page.waitForLoadState('networkidle');assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),kind+suffix+' overflow');if(suffix==='/delete')assert(await page.getByRole('button',{name:/Confirm /}).isDisabled());}}
}
assert.deepEqual(errors,[]);console.log(`PASS foundation ${width}px: 11 settings types, dedicated forms, existing detail/edit/deactivation, approval stage controls, no overflow or page errors`);await page.close();}}finally{await browser.close();}
