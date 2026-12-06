import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
const root=fileURLToPath(new URL('../../',import.meta.url));
const session=JSON.parse(execFileSync('docker',['compose','exec','-T','backend','python','manage.py','shell','-c',"import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='superadmin'); e=User.objects.get(username='eng.sky'); r=RefreshToken.for_user(u); r['sv']=u.security_version; print(json.dumps({'id':str(u.pk),'engineer':str(e.pk),'access':str(r.access_token),'refresh':str(r)}))"],{cwd:root,encoding:'utf8'}).trim().split('\n').at(-1));
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{
 for(const width of [360,768,1440]){
  const page=await browser.newPage({viewport:{width,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://localhost:5173/login');await page.evaluate(t=>{localStorage.setItem('bs.access',t.access);localStorage.setItem('bs.refresh',t.refresh);},session);
  await page.goto(`http://localhost:5173/settings/users/${session.id}`);
  await page.locator('.profile-access-item').first().waitFor();assert.equal(await page.locator('.profile-summary').count(),3);
  assert.equal(await page.locator('.profile-access-item').count(),2);assert.equal(await page.locator('.profile-summary b').first().innerText(),'1');
  assert.equal(await page.getByRole('button',{name:/Delete user/}).count(),0);
  await page.getByRole('button',{name:/Assign role/}).click();await page.waitForURL(/\/settings\/assignments\/new\?user=/);
  await page.waitForFunction(()=>document.querySelector('.record-savebar button[type=submit]')?.disabled===false);
  assert.match(await page.locator('.ant-select-selection-item').first().innerText(),/Super Admin/);
  await page.goto(`http://localhost:5173/settings/users/${session.engineer}`);await page.locator('.profile-access-item').first().waitFor();
  await page.getByRole('button',{name:/Edit profile/}).click();await page.waitForURL(/\/edit$/);await page.getByLabel('First name',{exact:true}).waitFor();
  await page.goto(`http://localhost:5173/settings/users/${session.engineer}`);await page.getByRole('button',{name:/Delete user/}).click();await page.waitForURL(/\/delete$/);await page.getByRole('textbox',{name:'Deletion reason'}).waitFor();
  await page.goto(`http://localhost:5173/settings/users/${session.id}`);await page.locator('.profile-access-item').first().waitFor();
  await page.evaluate(()=>{window.scrollTo(0,0);for(const a of document.getAnimations())if(a.effect?.getComputedTiming().iterations!==Infinity)a.finish();});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:`/tmp/bridgelink-profile-${width}.png`,fullPage:true});assert.deepEqual(errors,[]);
  console.log(`PASS profile ${width}px: unique role summary, entity access cards, prefilled assignment, edit/delete routes, self-delete protection, no errors/overflow`);await page.close();
 }
}finally{await browser.close();}
