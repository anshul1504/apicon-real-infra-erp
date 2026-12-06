import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright-core';

const token = (username) => JSON.parse(execFileSync('docker', ['compose', 'exec', '-T', 'backend', 'python', 'manage.py', 'shell', '-c', `import json; from iam.models import User; from rest_framework_simplejwt.tokens import RefreshToken; u=User.objects.get(username='${username}'); r=RefreshToken.for_user(u); print(json.dumps({'id':str(u.pk),'access':str(r.access_token),'refresh':str(r)}))`], { cwd: '..', encoding: 'utf8' }).trim().split('\n').at(-1));
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
try {
  for (const width of [360, 768, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const user = token('eng.sky');
    await page.goto('http://localhost:5173/login');
    await page.evaluate(u => {
      localStorage.setItem('bs.access', u.access); localStorage.setItem('bs.refresh', u.refresh);
      sessionStorage.setItem('bs.chat', JSON.stringify([{ role: 'user', content: 'LEGACY PRIVATE CHAT' }]));
      sessionStorage.setItem(`bs.chat.${u.id}`, 'invalid json');
    }, user);
    await page.goto('http://localhost:5173/');
    await page.getByRole('button', { name: 'Open assistant', exact: true }).click();
    assert.equal(await page.getByRole('dialog').getAttribute('aria-label'), 'Ask Span');
    assert.equal(await page.locator('.bot > header b').innerText(), 'Ask Span');
    const launcher = await page.locator('.bot-fab').boundingBox();
    const footer = await page.locator('.app-foot').boundingBox();
    if (footer.y < 900) assert(launcher.y + launcher.height < footer.y);
    const idle = await page.locator('.bot').boundingBox();
    assert(idle.width <= 360 && idle.height < 400);
    await page.screenshot({ path: `/tmp/bridgelink-idle-${width}.png` });
    await page.getByRole('button', { name: 'Create a request' }).click();
    await page.locator('.bubble.assistant:not(.typing)').waitFor();
    assert.match(await page.locator('.bubble.assistant:not(.typing)').innerText(), /material request/i);
    assert.equal(await page.getByText('LEGACY PRIVATE CHAT').count(), 0);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('bs.chat')), null);
    await page.getByPlaceholder('Ask anything…').fill('What is waiting for my approval?');
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('.bubble.assistant:not(.typing)').length === 2);
    assert.match(await page.locator('.bubble.assistant:not(.typing)').last().innerText(), /approval/i);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole('button', { name: 'Clear chat', exact: true }).click();
    await page.getByRole('button', { name: 'Create a request' }).waitFor();
    assert.deepEqual(errors, []);
    console.log(`PASS assistant ${width}px: help, approvals, invalid storage, legacy cleanup, clear chat, no page errors`);
    await page.close();
  }
} finally { await browser.close(); }
