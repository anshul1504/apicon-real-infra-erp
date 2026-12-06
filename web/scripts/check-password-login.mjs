import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const otp = [];
  page.on('request', r => { if (r.url().includes('/auth/otp/')) otp.push(r.url()); });
  await page.goto('http://localhost:5173/login');
  await page.getByLabel('Work email', { exact: true }).fill('eng.sky@apicon.demo');
  await page.getByRole('button', { name: /Continue/ }).click();
  await page.getByLabel('Password', { exact: true }).fill('Demo@123');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.waitForURL('http://localhost:5173/');
  await page.getByText('All modules', { exact: true }).first().waitFor();
  assert.deepEqual(otp, []);
  console.log('PASS real email/password login: workspace opens directly, no OTP endpoint requested');
} finally { await browser.close(); }
