import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('Пароль при вставке и автозаполнении', async ({ page }) => {
  await page.goto('/');
  const field = page.locator('#login-password');
  await page.locator('#login-username').fill('admin');
  for (const original of [' пробел ', 'λ']) {
    await field.evaluate((input, value) => { input.value = value; }, original);
    await page.locator('#login-form button[type=submit]').click();
    await expect(field).toHaveValue(original);
    await expect(page.getByText('Переключите раскладку на английскую')).toBeVisible();
  }
  await field.fill('я');
  await expect(field).toHaveValue('я');
});

test('Изменение политики', async ({ page }) => {
  await login(page, 'admin');
  await page.goto('/#/settings/security');
  const min = page.locator('[name=min_length]');
  await expect(min).toHaveValue('12');
  await min.fill('13');
  await page.locator('#security-policy button').click();
  await expect.poll(async () => (await (await page.request.get('/api/access/password-policy')).json()).min_length).toBe(13);
  await min.fill('12');
  await Promise.all([page.waitForResponse('**/password-policy'), page.locator('#security-policy button').click()]);
});
