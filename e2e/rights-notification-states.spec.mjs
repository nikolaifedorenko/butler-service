import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('права роли свернуты по разделам и раскрываются с клавиатуры', async ({ page }) => {
  await login(page, 'admin');
  const data = await (await page.request.get('/api/access')).json();
  const role = data.roles[0];
  const section = data.permissions[0].section;
  const permissions = data.permissions.filter(permission => permission.section === section);
  const allowed = permissions.filter(permission => role.effective.includes(permission.key)).length;
  await page.evaluate(() => window.navigate('access'));
  const roleSummary = page.locator('[data-role-summary]').first();
  const module = roleSummary.locator('details').filter({ has: page.locator('summary', { hasText: section }) });
  const label = module.locator('summary');
  await expect(label).toContainText(`${allowed} из ${permissions.length}`);
  const permission = module.getByText(permissions[0].title, { exact: true });
  await expect(permission).toBeHidden();
  await label.focus();
  await page.keyboard.press('Enter');
  await expect(permission).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(permission).toBeHidden();
});

test('сворачивание раздела не сбрасывает изменённое право при сохранении', async ({ page }) => {
  await login(page, 'admin');
  const data = await (await page.request.get('/api/access')).json();
  const role = data.roles[0], permission = data.permissions.find(p => !role.overrides[p.key]);
  const endpoint = `**/api/access/roles/${role.role}`;
  await page.route(endpoint, route => route.fulfill({ json: { ok: true } }));
  await page.evaluate(() => window.navigate('access'));
  await page.locator('[data-role]').first().click();
  const dialog = page.getByRole('dialog', { name: /Права роли/ });
  const summary = dialog.locator('summary').filter({ hasText: permission.section }).first();
  await summary.click();
  const count = summary.locator('[data-grant-count]');
  const before = Number(await count.textContent());
  const select = dialog.getByLabel(permission.title, { exact: true });
  await select.selectOption('deny');
  await expect(count).toHaveText(String(before + 1));
  await summary.click();
  await expect(select).toBeHidden();
  const saved = page.waitForRequest(request => request.method() === 'PUT' && request.url().endsWith('/roles/' + role.role));
  await dialog.getByRole('button', { name: 'Сохранить' }).click();
  expect((await saved).postDataJSON().grants[permission.key]).toBe('deny');
});

test('состояние сценария не меняется из-за настройки каналов, приём письма требует подтверждения', async ({ page }) => {
  await login(page, 'admin');
  const data = await (await page.request.get('/api/notify/config')).json();
  await page.route('**/api/notify/config', route => route.fulfill({ json: {
    ...data, config: { ...data.config, ready: { telegram: true, email: false } },
  } }));
  let confirmed = false;
  await page.route('**/api/notify/email/test', route => route.fulfill({ json: confirmed ? { message_id: 'test-message' } : {} }));
  await page.evaluate(() => window.navigate('settings'));
  await page.locator('#st-nav [data-st="notify"]').click();
  const settings = page.locator('#st-body');
  await expect(settings.getByRole('columnheader', { name: 'Состояние сценария' })).toBeVisible();
  await expect(settings.getByRole('row', { name: /Ночной отчёт/ })).toContainText('Доступен');
  await expect(settings.locator('[data-notify-channel="telegram"]')).toContainText('Настроен');
  await expect(settings.locator('[data-notify-channel="email"]')).toContainText('Не настроена');
  await settings.locator('#ne-test-to').fill('test@example.invalid');
  const send = settings.getByRole('button', { name: 'Отправить тестовое письмо' });
  await send.click();
  const result = settings.getByRole('status', { name: 'Результат отправки письма' });
  await expect(result).toContainText('Почтовый сервер не подтвердил приём письма');
  confirmed = true;
  await send.click();
  await expect(result).toContainText('Почтовый сервер принял тестовое письмо');
});

test('заполненный SMTP с нечитаемым паролем требует повторного ввода', async ({ page }) => {
  await login(page, 'admin');
  const data = await (await page.request.get('/api/notify/config')).json();
  await page.route('**/api/notify/config', route => route.fulfill({ json: {
    ...data, config: { ...data.config, email: { ...data.config.email, user: 'mailer' },
      ready: { ...data.config.ready, email: true }, unreadable: ['notify_smtp_password'] },
  } }));
  await page.evaluate(() => window.navigate('settings'));
  await page.locator('#st-nav [data-st="notify"]').click();
  const email = page.locator('#st-body [data-notify-channel="email"]');
  await expect(email).toContainText('Введите пароль заново');
  await expect(email).not.toContainText('Настроена');
});

for (const { input, save, field, confirmation } of [
  { input: '#nt-token', save: '#nt-save', field: 'notify_telegram_token', confirmation: 'Настройки Telegram сохранены' },
  { input: '#ne-pass', save: '#ne-save', field: 'notify_smtp_password', confirmation: 'Настройки почты сохранены' },
]) {
  test(`поле ${field} очищается после успешного сохранения`, async ({ page }) => {
    await login(page, 'admin');
    await page.route('**/api/notify/config', route => route.request().method() === 'PUT'
      ? route.fulfill({ json: { changed: [field] } })
      : route.continue());
    await page.evaluate(() => window.navigate('settings'));
    await page.locator('#st-nav [data-st=notify]').click();
    const secret = page.locator(input);
    await secret.fill('browser-test-1234');
    const otp = page.locator(save.replace('-save', '-code'));
    await otp.fill('012345');
    const [request] = await Promise.all([
      page.waitForRequest(r => r.method() === 'PUT' && r.url().endsWith('/api/notify/config')),
      page.locator(save).click(),
    ]);
    expect(request.postDataJSON().code).toBe('012345');
    await expect(otp).toHaveValue('');
    await expect(page.getByText(confirmation)).toBeVisible();
    await expect(secret).toHaveValue('');
  });
}

test('менеджер ведёт каталог и шаблоны без доступа к записи каналов', async ({ page }) => {
  await login(page, 'smirnov');
  await page.goto('/#/settings/notify');
  await expect(page.locator('#nt-chats')).toBeEnabled();
  await expect(page.locator('#np-save')).toBeEnabled();
  await expect(page.locator('#nt-token')).toBeDisabled();
  await expect(page.locator('#ne-host')).toBeDisabled();
  await expect(page.locator('#nt-save,#ne-save,#nt-code,#ne-code')).toHaveCount(0);
});

test('ошибка кода оставляет администратора в настройках и требует новый ввод', async ({ page }) => {
  await login(page, 'admin');
  await page.goto('/#/settings/notify');
  await page.fill('#nt-code', '012345');
  await page.route('**/api/notify/config', route => route.fulfill({
    status: 401, json: { detail: 'Неверный код' },
  }), { times: 1 });
  await page.locator('#nt-save').click();
  await expect(page.locator('#toast-host')).toContainText('Неверный код');
  await expect(page.locator('#nt-code')).toBeVisible();
  await expect(page.locator('#nt-code')).toHaveValue('');
});
