import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
try {
  for (const width of [360, 768, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    for (const route of ['/login', '/forgot-password', '/login/verify', '/reset-password']) {
      await page.goto('http://localhost:5173/login');
      await page.evaluate(purpose => sessionStorage.setItem('bs.challenge', JSON.stringify({ challengeId: '00000000-0000-0000-0000-000000000001', purpose, maskedEmail: 'u***@example.test', expiresIn: 300, resendIn: 60, sentAt: Date.now(), email: 'user@example.test' })), route === '/reset-password' ? 'reset' : 'login');
      await page.goto(`http://localhost:5173${route}`);
      await page.locator('.auth-title').waitFor();
      const metrics = await page.evaluate(() => ({ height: document.querySelector('.auth').getBoundingClientRect().height, body: document.documentElement.scrollHeight, width: document.documentElement.scrollWidth, screen: innerHeight, viewport: innerWidth, brand: document.querySelector('.auth-brand').getBoundingClientRect().height }));
      assert(metrics.width <= width, `${route} horizontal overflow`);
      if (width === 1440) assert(metrics.brand >= metrics.screen - 1, `${route} brand leaves blank grid row`);
      if (route === '/login') {
        assert(metrics.body <= 902, 'Login has extra vertical whitespace');
        await page.screenshot({ path: `/tmp/bridgelink-auth-fixed-${width}.png` });
        await page.getByLabel('Work email', { exact: true }).fill('user@example.test');
        await page.getByRole('button', { name: /Continue/ }).click();
        await page.getByLabel('Password', { exact: true }).waitFor();
        await page.getByRole('button', { name: 'Sign in', exact: true }).waitFor();
      }
    }
    assert.deepEqual(errors, []);
    console.log(`PASS auth layout ${width}px: login/password, OTP, forgot/reset, no extra grid row or horizontal overflow`);
    await page.close();
  }
} finally { await browser.close(); }
