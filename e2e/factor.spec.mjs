import { expect, test } from './fixtures.mjs';
import { DEMO_PASSWORD, factorCode } from './helpers.mjs';

test('Второй фактор после перезагрузки и однократное подтверждение', async ({ page }) => {
  const code = factorCode("admin");
  await page.goto('/');
  await page.locator('#login-username').fill('admin');
  await page.locator('#login-password').fill(DEMO_PASSWORD);
  await page.locator('#login-form button[type=submit]').click();
  const input = page.locator('[autocomplete="one-time-code"]:visible');
  await expect(input).toHaveCount(1);
  expect((await page.request.get('/api/auth/me')).status()).toBe(401);
  await page.reload();
  await input.fill(code);
  await page.locator('#factor-form button[type=submit]').click();
  await expect(page.locator('#app')).toBeVisible();
  expect((await page.request.get('/api/auth/factor/status')).status()).toBe(401);
});
