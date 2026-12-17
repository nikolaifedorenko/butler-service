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

test('Поля смены пароля и карточки сотрудника не отправляют недопустимый ввод', async ({ page }) => {
  await login(page, 'admin');
  const writes = [];
  await page.route(/\/api\/(auth\/change-password|employees(?:\/\d+)?)$/, route => {
    if (route.request().method() === 'GET') return route.continue();
    writes.push(route.request().method());
    return route.fulfill({ status: 422, json: { detail: 'Запись не ожидалась' } });
  });
  const checkFields = async ids => {
    for (const id of ids) await page.locator('#' + id).fill('x'.repeat(12));
    for (const id of ids) {
      const field = page.locator('#' + id);
      const hint = page.locator('#' + id + '-layout');
      await field.fill('я');
      await expect(hint).toHaveText('Переключите раскладку на английскую');
      await field.fill('x'.repeat(12));
      await expect(hint).toBeHidden();
      await field.evaluate(input => { input.value = ' λ '; });
      await page.locator('#modal [data-save]').click();
      await expect(hint).toBeVisible();
      await expect(field).toHaveValue(' λ ');
      await field.fill('x'.repeat(12));
    }
    expect(writes).toEqual([]);
  };
  await page.locator('#change-pass-btn').click();
  await checkFields(['cp-old', 'cp-new', 'cp-new2']);
  await page.locator('#modal [data-cancel]').click();
  await page.locator('#sidenav').getByRole('button', { name: 'Сотрудники', exact: true }).click();
  await page.locator('#view-employees').getByRole('button', { name: 'Добавить сотрудника' }).click();
  await page.locator('#e-full').fill('Проверка Пароля');
  await checkFields(['e-pass', 'e-pass2']);
});
