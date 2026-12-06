import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright-core';
const token = username => JSON.parse(execFileSync('docker', ['compose','exec','-T','backend','python','manage.py','shell','-c',`import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='${username}'); r=RefreshToken.for_user(u); r['sv']=u.security_version; print(json.dumps({'access':str(r.access_token),'refresh':str(r)}))`], { cwd:'..', encoding:'utf8' }).trim().split('\n').at(-1));
const browser = await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
async function signIn(page, user) { await page.goto('http://localhost:5173/login'); await page.evaluate(t=>{localStorage.setItem('bs.access',t.access);localStorage.setItem('bs.refresh',t.refresh);},token(user)); }
async function capture(page, path) { await page.evaluate(() => { window.scrollTo(0,0); for (const a of document.getAnimations()) if (a.effect?.getComputedTiming().iterations !== Infinity) a.finish(); }); await page.screenshot({path,fullPage:true}); }
async function fits(page) { assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Horizontal page overflow'); }
try {
 for(const width of [360,768,1440]) {
  const page=await browser.newPage({viewport:{width,height:1000}}); const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await signIn(page,'superadmin');
  await page.goto('http://localhost:5173/settings/company');
  await page.getByRole('heading',{name:'Apicon Real Infra',exact:true}).waitFor();
  assert.equal(await page.getByRole('link',{name:'Download company profile'}).getAttribute('href'),'/documents/apicon-company-profile.pdf');
  if(width===1440){ const pdf=await page.request.get('http://localhost:5173/documents/apicon-company-profile.pdf');assert.equal(pdf.status(),200);assert.equal((await pdf.body()).subarray(0,5).toString(),'%PDF-'); }
  await page.getByRole('button',{name:/Edit company profile/}).first().click();await page.waitForURL(/\/settings\/company\/[^/]+\/edit$/);
  await page.getByLabel('Organisation name',{exact:true}).waitFor();assert.equal(await page.locator('.ant-modal').count(),0);await fits(page);
  await page.getByRole('button',{name:/Back to organisation/}).click();
  await capture(page,`/tmp/bridgelink-settings-company-${width}.png`);
  await page.goto('http://localhost:5173/settings/roles');await page.locator('.admin-role-card').first().waitFor();assert.equal(await page.locator('.admin-role-card').count(),39);await fits(page);
  await page.goto('http://localhost:5173/settings/permissions?role=STORE_CHECKER');await page.locator('.matrix-summary').waitFor();
  const cols=await page.locator('.matrix-panel th').count();await page.getByRole('switch',{name:'Show all permission actions'}).click();assert(await page.locator('.matrix-panel th').count()>cols);await page.getByRole('switch',{name:'Show all permission actions'}).click();
  assert.equal(await page.locator('.module-links').count(),0);assert.equal(await page.locator('.matrix-panel .ant-alert').count(),0);await fits(page);
  await capture(page,`/tmp/bridgelink-settings-matrix-${width}.png`);
  await page.goto('http://localhost:5173/settings/users');await page.locator('.directory-person').first().waitFor();assert.equal(await page.locator('.directory-kpi').count(),4);
  assert.equal(await page.locator('.ant-pagination').evaluate(el=>getComputedStyle(el).justifyContent),'center');
  await capture(page,`/tmp/bridgelink-settings-users-${width}.png`);
  await page.locator('.directory-person').first().click();await page.waitForURL(/\/settings\/users\/[^/]+$/);await page.locator('.profile-hero-person').waitFor();await fits(page);
  await page.getByRole('button',{name:/Back to users/}).click();await page.getByRole('button',{name:/Add user/}).click();await page.waitForURL('http://localhost:5173/settings/users/new');await page.getByLabel('First name',{exact:true}).waitFor();await fits(page);
  await page.getByRole('button',{name:/Back to users/}).click();if(width<768){const row=page.locator('tr[data-row-key]').filter({has:page.getByText('Sunil Yadav',{exact:true})});await row.getByRole('button',{name:/Actions for/}).click();await page.getByRole('menuitem',{name:/Delete/}).click();}else await page.getByRole('button',{name:/^Delete /}).first().click();await page.waitForURL(/\/delete$/);await page.getByRole('textbox',{name:'Deletion reason'}).waitFor();assert(await page.getByRole('button',{name:'Confirm delete'}).isDisabled());
  await page.goto('http://localhost:5173/settings/roles?tab=assignments');await page.locator('.directory-kpi').first().waitFor();assert.equal(await page.locator('.directory-kpi').count(),4);await fits(page);
  await page.locator('.directory-table tbody tr[data-row-key]').first().waitFor();await capture(page,`/tmp/bridgelink-settings-assignments-${width}.png`);
  await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));await page.waitForTimeout(100);assert.equal(Math.round((await page.locator('.app-header').boundingBox()).y),0);
  await page.getByRole('button',{name:/Add assignment/}).click();await page.waitForURL('http://localhost:5173/settings/assignments/new');await page.getByLabel('Valid from',{exact:true}).waitFor();assert.equal(await page.locator('.record-form-card').count(),3);await fits(page);
  assert.deepEqual(errors,[]);console.log(`PASS settings ${width}px: profile/PDF, role cards/matrix, user CRUD routes, assignment form, centered pagination, sticky breadcrumbs, no submenu/overflow/errors`);await page.close();
 }
 const page=await browser.newPage();await signIn(page,'eng.sky');await page.goto('http://localhost:5173/settings/permissions');await page.getByText('You don’t have access to this module',{exact:true}).waitFor();assert.equal(await page.evaluate(async()=>{const r=await fetch('/api/v1/settings/users',{headers:{Authorization:'Bearer '+localStorage.getItem('bs.access')}});return r.status;}),403);console.log('PASS non-admin navigation and settings API denied');await page.close();
}finally{await browser.close();}
