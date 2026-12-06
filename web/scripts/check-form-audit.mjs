import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
const root=fileURLToPath(new URL('../../',import.meta.url));
const credentials=()=>JSON.parse(execFileSync('docker',['compose','exec','-T','backend','python','manage.py','shell','-c',"import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='superadmin'); r=RefreshToken.for_user(u); r['sv']=u.security_version; print(json.dumps({'access':str(r.access_token),'refresh':str(r)}))"],{cwd:root,encoding:'utf8'}).trim().split('\n').at(-1));
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try {
 for(const width of (process.env.FORM_WIDTH ? [Number(process.env.FORM_WIDTH)] : [360,768,1024,1440])){
  const page=await browser.newPage({viewport:{width,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://localhost:5173/login');await page.evaluate(t=>{localStorage.setItem('bs.access',t.access);localStorage.setItem('bs.refresh',t.refresh);},credentials());
  for(const resource of ['users','entities','projects','sites','assignments','delegations']){
   await page.goto(`http://localhost:5173/settings/${resource}/new`);await page.locator('.record-editor').waitFor();
   await page.locator('.record-savebar button[type=submit]').waitFor();
   const shape=await page.evaluate(()=>{const c=document.querySelector('.content'),f=document.querySelector('.record-editor'),s=getComputedStyle(c);return{form:f.getBoundingClientRect().width,available:c.getBoundingClientRect().width-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight),overflow:document.documentElement.scrollWidth>innerWidth};});
   assert(Math.abs(shape.form-shape.available)<3,`${resource} form does not fill content width`);assert(!shape.overflow,`${resource} overflow`);
  }
  await page.goto('http://localhost:5173/settings/users/new');
  await page.waitForFunction(()=>document.querySelector('.record-savebar button[type=submit]')?.disabled===false);
  await page.evaluate(()=>{for(const a of document.getAnimations())if(a.effect?.getComputedTiming().iterations!==Infinity)a.finish();});await page.screenshot({path:`/tmp/bridgelink-full-width-form-${width}.png`,fullPage:true});
  await page.locator('.record-savebar button[type=submit]').click();
  await page.getByText('First name is required',{exact:true}).waitFor();await page.getByText('Username is required',{exact:true}).waitFor();
  await page.getByLabel('First name',{exact:true}).fill('Audit');await page.getByLabel('Username',{exact:true}).fill('audit.user');await page.getByLabel('Work email',{exact:true}).fill('invalid-email');
  await page.locator('.record-savebar button[type=submit]').click();await page.getByText('Enter a valid email address',{exact:true}).waitFor();
  assert.equal(await page.getByLabel('First name',{exact:true}).getAttribute('maxlength'),'150');
  await page.route('**/api/v1/settings/users',async route=>{if(route.request().method()!=='POST')return route.continue();await route.fulfill({status:422,contentType:'application/json',body:JSON.stringify({code:'VALIDATION_FAILED',message:'Validation failed',fieldErrors:{email:['Already in use']}})});});
  await page.getByLabel('Work email',{exact:true}).fill('audit@example.test');await page.locator('.record-savebar button[type=submit]').click();await page.getByText('Already in use',{exact:true}).waitFor();
  await page.goto('http://localhost:5173/settings/assignments/new');await page.locator('.record-savebar button[type=submit]').click();await page.getByText('Select at least one project',{exact:true}).waitFor();
  await page.getByRole('switch').click();await page.locator('.record-savebar button[type=submit]').click();await page.getByText('Select at least one project',{exact:true}).waitFor({state:'hidden'});
  await page.goto('http://localhost:5173/settings/sites/new');await page.getByLabel('Latitude',{exact:true}).fill('22.7196');await page.locator('.record-savebar button[type=submit]').click();await page.getByText('Provide both latitude and longitude',{exact:true}).first().waitFor();
  await page.goto('http://localhost:5173/procurement/material-requests/new');await page.locator('.lines-row').first().waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Material line form overflow');
  assert.deepEqual(errors,[]);console.log(`PASS form audit ${width}px: six full-width forms, required/conditional fields, inline server errors, coordinate validation, no overflow/errors`);await page.close();
 }
}finally{await browser.close();}
