import { expect, test } from './fixtures.mjs';
import { ADMIN_PASSWORD, factorCode, finishFactor, login } from './helpers.mjs';

async function enterPassword(page) {
  await page.goto('/');
  await page.locator('#login-username').fill('admin');
  await page.locator('#login-password').fill(ADMIN_PASSWORD);
  await page.locator('#login-form button[type=submit]').click();
  await expect(page.locator('[autocomplete="one-time-code"]:visible')).toHaveCount(1);
}

test('Код с ведущим нулём после обновления страницы', async ({ page }) => {
  const code = factorCode('admin', null, 'zero');
  expect(code.startsWith('0')).toBe(true);
  await enterPassword(page);
  expect((await page.request.get('/api/auth/me')).status()).toBe(401);
  await page.reload();
  await finishFactor(page, code);
  await expect(page.locator('#app')).toBeVisible();
  expect((await page.request.get('/api/auth/factor/status')).status()).toBe(401);
});

test('Проверка в двух вкладках открывает один сеанс', async ({ page, context }) => {
  const code = factorCode('admin');
  await enterPassword(page);
  const peer = await context.newPage();
  await peer.goto('/');
  await expect(peer.locator('#factor-code')).toBeVisible();
  const statuses = await Promise.all([page, peer].map(tab => tab.evaluate(async value => {
    const csrf = document.cookie.split('; ').find(pair => pair.startsWith('tt_csrf=')).split('=')[1];
    const response = await fetch('/api/auth/factor/verify', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ code: value }),
    });
    return response.status;
  }, code)));
  expect(statuses.sort()).toEqual([200, 401]);
  await peer.close();
});

test('Замена после перезагрузки и однократный показ комплекта', async ({ page }) => {
  await login(page, 'admin');
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'tt_csrf').value;
  const rotated = await page.request.post('/api/auth/factor/backup/rotate', {
    data: { code: factorCode('admin') }, headers: { 'X-CSRF-Token': csrf },
  });
  expect(rotated.status()).toBe(200);
  const backup = (await rotated.json()).backup_codes[0];
  await page.locator('#logout-btn').click();
  await expect(page.locator('#login-form')).toBeVisible();
  await enterPassword(page);
  await page.locator('#factor-backup').click();
  await finishFactor(page, backup);
  await expect(page.locator('#factor-qr')).toHaveAttribute('src', /^data:image/);
  const unchanged = await page.locator('#factor-key').textContent();
  await page.reload();
  await expect(page.locator('#factor-qr')).toHaveAttribute('src', /^data:image/);
  expect(await page.locator('#factor-key').textContent() === unchanged).toBe(true);
  await finishFactor(page, factorCode('admin', page, 'candidate'));
  await expect(page.locator('#factor-complete')).toBeVisible();
  expect(new Set((await page.locator('#factor-codes').textContent()).split('\n')).size).toBe(10);
  await page.reload();
  await expect(page.locator('#login-form')).toBeVisible();
  await expect(page.locator('#factor-codes')).toBeEmpty();
  expect((await page.request.get('/api/auth/factor/status')).status()).toBe(401);
  await login(page, 'admin');
});

async function startAt(page, next) {
  await page.route('**/api/auth/factor/status', route => route.fulfill({ json: { next } }));
  await page.goto('/');
  await expect(page.locator('#factor-form')).toHaveAttribute('data-step', next);
}

test('Просроченный пароль требует английскую раскладку и повторный вход после сохранения', async ({ page }) => {
  await startAt(page, 'verify');
  await page.route('**/api/auth/factor/verify', route => route.fulfill({ json: { next: 'change_password' } }));
  await finishFactor(page, '012345');
  const field = page.locator('#factor-code');
  await expect(page.locator('#factor-label')).toContainText('Срок пароля истёк');
  await expect(field).toHaveAttribute('type', 'password');
  await expect(field).toHaveAttribute('autocomplete', 'new-password');
  const submitted = [];
  await page.route('**/api/auth/factor/password', route => {
    const body = route.request().postDataJSON();
    submitted.push(Object.keys(body));
    return route.fulfill({ json: { next: 'login' } });
  });
  await finishFactor(page, 'неверная раскладка');
  await expect(page.locator('#factor-code-layout')).toContainText('Переключите раскладку на английскую');
  await expect(field).toHaveAttribute('aria-invalid', 'true');
  await expect(field).toHaveValue('неверная раскладка');
  expect(submitted).toEqual([]);
  await finishFactor(page, crypto.randomUUID());
  await expect(page.locator('#factor-message')).toContainText('Войдите заново');
  expect(submitted).toEqual([['new_password']]);
  await expect(page.locator('#factor-codes')).toBeEmpty();
  await page.locator('#factor-login').click();
  await expect(page.locator('#login-form')).toBeVisible();
  await expect(field).toHaveValue('');
});

test('Отказ при проверке резервного кода очищает поле и разрешает повтор', async ({ page }) => {
  await startAt(page, 'verify');
  await page.locator('#factor-backup').click();
  await expect(page.locator('#factor-label')).toContainText('Резервный код');
  await expect(page.locator('#factor-code')).toHaveAttribute('inputmode', 'text');
  await page.route('**/api/auth/factor/backup', route =>
    route.fulfill({ status: 401, json: { detail: 'Неверный код' } }));
  await finishFactor(page, 'invalid-backup');
  await expect(page.locator('#factor-error')).toHaveText('Неверный код');
  await expect(page.locator('#factor-code')).toHaveValue('');
  await expect(page.locator('#factor-code')).toBeFocused();
  await expect(page.locator('#factor-form [type=submit]')).toBeEnabled();
  await page.locator('#factor-cancel').click();
  await expect(page.locator('#login-form')).toBeVisible();
  await expect(page.locator('#factor-error')).toBeEmpty();
});

test('Отказ при подключении устройства не показывает ключ или QR-код', async ({ page }) => {
  await page.route('**/api/auth/factor/setup', route =>
    route.fulfill({ status: 403, json: { detail: 'Подключение недоступно' } }));
  await startAt(page, 'setup');
  await expect(page.locator('#factor-error')).toHaveText('Подключение недоступно');
  await expect(page.locator('#factor-key')).toBeEmpty();
  await expect(page.locator('#factor-qr')).not.toHaveAttribute('src');
});

for (const cancel of [true, false]) {
  test('Поздний ответ подключения не раскрывает ключ после ' + (cancel ? 'отмены' : 'смены шага'), async ({ page }) => {
    await startAt(page, 'verify');
    const gate = Promise.withResolvers();
    await page.route('**/api/auth/factor/setup', async route => {
      await gate.promise;
      await route.fulfill({ json: { manual_key: 'unused', qr_svg: '<svg/>' } });
    });
    await page.route('**/api/auth/factor/status', route => route.fulfill({ json: { next: 'setup' } }), { times: 1 });
    const refresh = () => page.evaluate(async () => (await import('/static/js/app.js')).bootApp());
    const requested = page.waitForRequest('**/api/auth/factor/setup');
    const pending = refresh();
    try {
      await requested;
      // Индикатор загрузки перекрывает кнопку для мыши, пока сервер не ответил.
      if (cancel) await page.locator('#factor-cancel').press('Enter');
      else await refresh();
    } finally {
      gate.resolve();
      await pending;
    }
    expect((await (await requested).response())?.status()).toBe(200);
    if (cancel) await expect(page.locator('#login-form')).toBeVisible();
    else await expect(page.locator('#factor-label')).toHaveText('Одноразовый код');
    await expect(page.locator('#factor-error')).toBeEmpty();
    await expect(page.locator('#factor-key')).toBeEmpty();
    await expect(page.locator('#factor-qr')).not.toHaveAttribute('src');
  });
}

test('Достигнутый лимит сеансов передаёт список на выбор без входа', async ({ page }) => {
  await startAt(page, 'verify');
  const sessions = [{ id: 14, current: false, impersonated: false, created_at: '2026-12-10T01:00:00Z',
    last_activity_at: '2026-12-10T02:00:00Z', expires_at: '2026-12-11T01:00:00Z' }];
  await page.route('**/api/auth/factor/verify', route => route.fulfill({ json: { next: 'choose_session', sessions } }));
  await page.evaluate(() => {
    window.addEventListener('security-replace', event => { window.sessionChoices = event.detail.sessions; }, { once: true });
  });
  await finishFactor(page, '012345');
  await expect(page.locator('#factor-form')).toBeHidden();
  expect(await page.evaluate(() => window.sessionChoices)).toEqual(sessions);
  await expect(page.locator('#app')).toBeHidden();
});

test('Ошибка приглашения при входе имеет приоритет над прежним шагом', async ({ page }) => {
  await page.route('**/api/auth/factor/status', route => route.fulfill({ json: { next: 'verify' } }));
  await page.goto('/?login_error=invite');
  await expect(page.locator('#login-error')).toContainText('Запросите приглашение у администратора');
  await expect(page.locator('#factor-form')).toBeHidden();
  await expect(page).not.toHaveURL(/login_error/);
});

test('после сбоя формы вкладка открывает исходные настройки при подтверждённом входе в соседней вкладке', async ({ page, context }) => {
  await page.goto('/#/settings/access/task-rules');
  await page.route('**/api/auth/login-form', route => route.fulfill({ status: 503, contentType: 'text/html; charset=utf-8', body: 'Сервис временно недоступен' }));
  await page.locator('#login-username').fill('admin');
  await page.locator('#login-password').fill(ADMIN_PASSWORD);
  await page.locator('#login-form button[type=submit]').click();
  await expect(page.locator('body')).toHaveText('Сервис временно недоступен');
  const peer = await context.newPage();
  await login(peer, 'admin');
  await page.goto('/');
  await expect(page.locator('#st-nav')).toBeVisible();
  await expect(page).toHaveURL(/#\/settings\/access\/task-rules$/);
});
