import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('подтверждение закрывает именно выбранную смену, даже если за это время началась другая', async ({ page }) => {
  await login(page, 'admin');
  const current = '**/api/night/today';
  const close = '**/api/night/reports/*/close';
  const report = { id: 52, date: '2026-11-27', status: 'open', readonly: false, shift_label: '',
    deadline: '2026-11-28T08:00:00+03:00', areas: [], zones: [] };
  await page.route(close, r => r.fulfill({ status: 422, json: { detail: 'Смена уже закрыта' } }));
  await page.route(current, r => r.fulfill({ json: { available: true, report } }));
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-sub')).toContainText('27.11.2026');
  await page.locator('#night-close').click();
  await expect(page.locator('#modal [data-yes]')).toBeVisible();
  Object.assign(report, { id: 53, date: '2026-11-28', deadline: '2026-11-29T08:00:00+03:00' });
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(page.locator('#night-sub')).toContainText('28.11.2026');
  const [req] = await Promise.all([page.waitForRequest(close), page.locator('#modal [data-yes]').click()]);
  expect(new URL(req.url()).pathname).toBe('/api/night/reports/52/close');
  await expect(page.locator('#toast-host')).toContainText('Смена уже закрыта');
});
