import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('Пароль при вставке и автозаполнении', async ({ page }) => {
  await page.goto('/');
  const writes = [];
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/auth/login-form') writes.push('login');
  });
  const field = page.locator('#login-password');
  await page.locator('#login-username').fill('admin');
  for (const original of [' пробел ', 'λ']) {
    await field.evaluate((input, value) => { input.value = value; }, original);
    await page.locator('#login-form button[type=submit]').click();
    await expect(field).toHaveValue(original);
    await expect(page.getByText('Переключите раскладку на английскую')).toBeVisible();
  }
  await field.fill('я');
  await page.locator('#login-form button[type=submit]').click();
  await expect(field).toHaveValue('я');
  await expect(page.locator('#login-password-layout')).toHaveText('Переключите раскладку на английскую');
  expect(writes).toEqual([]);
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

test('Форма смены пароля отклоняет нелатинские буквы, карточка сотрудника не запрашивает пароль', async ({ page }) => {
  await login(page, 'admin');
  const writes = [];
  await page.route(/\/api\/(auth\/change-password|employees(?:\/\d+)?)$/, route => {
    if (route.request().method() === 'GET') return route.continue();
    writes.push(route.request().method());
    return route.fulfill({ status: 422, json: { detail: 'Запись не ожидалась' } });
  });
  const checkFields = async (ids, mismatch) => {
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
    await page.locator('#' + ids.at(-1)).fill('y'.repeat(12));
    const warnings = page.locator('.toast.warn').filter({ hasText: mismatch });
    await expect(warnings).toHaveCount(0, { timeout: 7000 });
    await page.locator('#modal [data-save]').click();
    await expect(warnings).toBeVisible();
    expect(writes).toEqual([]);
  };
  await page.locator('#change-pass-btn').click();
  await page.locator('#cp-old').fill('x'.repeat(12));
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#toast-host')).toContainText('Введите новый пароль');
  await checkFields(['cp-old', 'cp-new', 'cp-new2'], 'Новый пароль и подтверждение не совпадают');
  await page.locator('#modal [data-cancel]').click();
  await page.locator('#sidenav').getByRole('button', { name: 'Сотрудники', exact: true }).click();
  await page.locator('#view-employees').getByRole('button', { name: 'Добавить сотрудника' }).click();
  await page.locator('#e-full').fill('Проверка Пароля');
  await expect(page.locator('#modal input[type=password]')).toHaveCount(0);
  await page.locator('#modal [data-cancel]').click();
  await page.locator('#view-employees [data-card]').first().click();
  await page.locator('#modal [data-edit]').click();
  await expect(page.locator('#e-login')).not.toHaveValue('');
  await expect(page.locator('#modal input[type=password]')).toHaveCount(0);
});

test('Безопасность показывает ошибки чтения и сохраняет черновик при отказе записи', async ({ page }) => {
  await login(page, 'admin');
  const url = '**/api/access/password-policy';
  await page.route(url, route => route.fulfill({
    status: 403, json: { detail: 'Чтение политики недоступно' },
  }), { times: 1 });
  await page.goto('/#/settings/security');
  await expect(page.locator('.toast.err')).toHaveText('Чтение политики недоступно');
  await expect(page.locator('#security-policy')).toHaveCount(0);
  await page.goto('/#/settings/access');
  await expect(page.locator('#ac-tabs')).toBeVisible();
  await page.goto('/#/settings/security');
  const form = page.locator('#security-policy');
  const age = form.locator('[name=max_age_days]');
  await age.fill('30');
  await form.locator('[name=require_upper]').check();
  await page.route(url, route => route.fulfill({
    status: 403, json: { detail: 'Запись политики недоступна' },
  }), { times: 1 });
  const [request] = await Promise.all([page.waitForRequest(url), form.locator('button').click()]);
  expect(request.postDataJSON()).toMatchObject({ max_age_days: 30, require_upper: true });
  await expect(page.getByText('Запись политики недоступна')).toBeVisible();
  await expect(form.locator('button')).toBeEnabled();
  await expect(age).toHaveValue('30');
  await expect(form.locator('[name=require_upper]')).toBeChecked();
});

test('Запоздалое чтение политики не заменяет новый экран настроек', async ({ page }) => {
  await login(page, 'admin');
  const url = '**/api/access/password-policy';
  const pending = Promise.withResolvers();
  await page.route(url, route => pending.resolve(route), { times: 1 });
  await page.goto('/#/settings/security');
  const held = await pending.promise;
  await page.goto('/#/settings/access');
  await expect(page.locator('#ac-tabs')).toBeVisible();
  const [response] = await Promise.all([page.waitForResponse(url), held.continue()]);
  await response.finished();
  await expect(page.locator('#loading')).toBeHidden();
  await expect(page.locator('#security-policy')).toHaveCount(0);
  await expect(page.locator('#ac-tabs')).toBeVisible();
});
