import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
try {
  for (const width of [360, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const requests = [], errors = [];
    page.on('request', r => { if (r.url().includes('/assistant/')) requests.push(r.url()); });
    page.on('pageerror', e => errors.push(e.message));
    for (const route of ['/login', '/forgot-password']) {
      await page.goto(`http://localhost:5173${route}`);
      await page.getByRole('button', { name: 'Open assistant', exact: true }).click();
      await page.getByRole('button', { name: 'OTP not received', exact: true }).click();
      assert.match(await page.locator('.bubble.assistant').innerText(), /Spam/);
      await page.getByPlaceholder('Ask about sign-in or OTP…').fill('Show all pending approvals');
      await page.getByRole('button', { name: 'Send', exact: true }).click();
      assert.match(await page.locator('.bubble.assistant').last().innerText(), /sign in first/);
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await page.waitForTimeout(250);
      const fab = await page.locator('.bot-fab').boundingBox();
      const footer = await page.locator('.auth-foot').boundingBox();
      assert(fab.y + fab.height < footer.y, 'Launcher must sit above footer');
      assert.equal(await page.evaluate(() => sessionStorage.getItem('bs.auth-help')), null);
    }
    assert.deepEqual(requests, []); assert.deepEqual(errors, []);
    console.log(`PASS auth help ${width}px: login/reset, OTP help, ERP refusal, no assistant API calls, above footer`);
    await page.close();
  }
} finally { await browser.close(); }
