import { expect, test } from './fixtures.mjs';

test('приглашение очищает адрес и не отправляет код до явного запроса', async ({ page }) => {
  const sends = [];
  await page.route('**/api/auth/invitations/send-code', route => {
    sends.push(route.request().postDataJSON());
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto('/#invite=synthetic');
  const button = page.getByRole('button', { name: 'Получить код' });
  await expect(button).toBeVisible();
  expect(new URL(page.url()).hash).toBe('');
  expect(sends).toEqual([]);
  await button.click();
  await expect(page.getByText('Проверьте личный чат Telegram')).toBeVisible();
  await expect.poll(() => sends).toEqual([{ token: 'synthetic' }]);
});

for (const scenario of ['invite', 'recover', 'email']) {
  test('явное подтверждение ' + scenario, async ({ page }) => {
    const path = { invite: 'invitations/activate', recover: 'recovery/complete', email: 'contacts/verify-email' }[scenario];
    await page.route('**/api/auth/' + path, r => r.fulfill({ json: { ok: true } }));
    await page.goto('/#' + scenario + '=synthetic');
    const form = page.locator('#security-entry form');
    await expect(form).toBeVisible();
    if (scenario === 'invite') await form.locator('[autocomplete=one-time-code]').fill('12345678');
    const sent = page.waitForRequest('**/api/auth/' + path);
    await form.locator('button[type=submit]').click();
    if (scenario === 'email') {
      await expect(page.getByText('Почта подтверждена. Сообщите администратору')).toBeVisible();
      await expect(page.locator('#security-entry form')).toHaveCount(0);
    }
    expect((await sent).postDataJSON()).toEqual(scenario === 'invite'
      ? { token: 'synthetic', code: '12345678' } : { token: 'synthetic' });
  });
}

for (const mode of ['invite', 'recover']) {
  test('проверка раскладки перед отправкой ' + mode, async ({ page }) => {
    await page.goto('/#' + mode + '=synthetic');
    const form = page.locator('#security-entry form');
    const password = form.locator('input[type=password]');
    await password.fill('Пароль');
    await expect(form.getByRole('alert')).toContainText('Переключите раскладку на английскую');
    await expect(password).toHaveAttribute('aria-invalid', 'true');
    await password.fill('ValidASCII!');
    await expect(password).toHaveAttribute('aria-invalid', 'false');
    await expect(form.getByRole('alert')).toHaveCount(0);
  });
}

import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { apiLogin, DEMO_PASSWORD, factorCode, finishFactor, login } from './helpers.mjs';

async function adminHeaders(request) {
  const { cookies } = await request.storageState();
  return { 'X-CSRF-Token': cookies.find(c => c.name === 'tt_csrf').value };
}

async function createEmployee(request) {
  const username = 'start-' + randomUUID().slice(0, 8);
  const response = await request.post('/api/employees', { headers: await adminHeaders(request),
    data: { username, full_name: 'Новый Сотрудник ' + username, schedule_group: 'Смена 1' } });
  expect(response.status()).toBe(200);
  return response.json();
}

async function enroll(page) {
  const text = page.locator('#factor-key');
  await expect(text).toBeVisible();
  await page.waitForFunction(() => !!document.getElementById('factor-key')?.textContent);
  const code = execFileSync('python3', ['-c', `
import sys, psycopg2, pyotp
from tools.scenario_db import SERVER
with psycopg2.connect(SERVER.replace("postgresql+psycopg2:", "postgresql:") + "/butler_scn_e2e") as db:
    with db.cursor() as cursor:
        cursor.execute("SELECT step FROM e2e_clock")
        print(pyotp.TOTP(sys.stdin.read()).generate_otp(cursor.fetchone()[0]))
`], { input: await text.textContent(), encoding: 'utf8' }).trim();
  await finishFactor(page, code);
  await expect(page.locator('#factor-login')).toBeVisible();
  expect((await page.request.get('/api/auth/me')).status()).toBe(401);
  await page.locator('#factor-login').click();
}

async function activateByInvitation(page, request, proof, headers) {
  const issued = await request.post('/api/auth/invitations', { data: proof, headers });
  expect(issued.status()).toBe(200);
  const invite = await issued.json();
  await page.goto('/');
  const entry = page.locator('#security-entry');
  await entry.getByText('Активировать приглашение').click();
  await entry.locator('[name=token]').fill(invite.token);
  await entry.locator('[name=code]').fill(invite.code);
  await entry.locator('[name=password]').fill(DEMO_PASSWORD);
  await entry.locator('[type=submit]').click();
  await enroll(page);
}

test('очная активация, сброс пароля и новое подключение устройства', async ({ page, request }) => {
  test.setTimeout(90000);
  await request.get('/');
  expect((await apiLogin(request, 'admin')).status()).toBe(200);
  const headers = await adminHeaders(request);
  const employee = await createEmployee(request);
  const proof = { employee_id: employee.id, personal: true, identity_checked: true };
  await activateByInvitation(page, request, proof, headers);
  await login(page, employee.username);
  const entry = page.locator('#security-entry');
  const changed = randomUUID() + 'A1!';
  for (const purpose of ['password', 'device']) {
    const grant = await request.post('/api/auth/recovery/approve', {
      headers, data: { ...proof, purpose, code: factorCode('admin') },
    });
    expect(grant.status()).toBe(200);
    await page.context().clearCookies();
    await page.goto('/');
    await entry.getByText('Ввести разрешение на восстановление').click();
    await entry.locator('[name=token]').fill((await grant.json()).token);
    if (purpose === 'password') await entry.locator('[name=password]').fill(changed);
    await Promise.all([page.waitForEvent('load'), entry.locator('[type=submit]').click()]);
    if (purpose === 'device') await enroll(page);
    await page.locator('#login-username').fill(employee.username);
    await page.locator('#login-password').fill(changed);
    await page.locator('#login-form [type=submit]').click();
    await finishFactor(page, factorCode(employee.username));
    await expect(page.locator('#app')).toBeVisible();
  }
});

test('отзыв остальных сеансов и замена при ограничении устройств', async ({ page, request, browser, baseURL }) => {
  test.setTimeout(90000);
  await request.get('/');
  expect((await apiLogin(request, 'admin')).status()).toBe(200);
  const headers = await adminHeaders(request);
  const limits = await (await request.get('/api/auth/limits')).json();
  const other = await browser.newPage({ baseURL });
  const third = await browser.newPage({ baseURL });
  try {
    await login(page, 'ivanov');
    await login(other, 'ivanov');
    await page.evaluate(() => window.navigate('me'));
    await page.locator('#view-me').getByText('Активные сеансы').click();
    await page.getByRole('button', { name: 'Завершить остальные' }).click();
    await expect.poll(async () => (await other.request.get('/api/auth/me')).status()).toBe(401);
    await login(third, 'ivanov');
    expect((await request.put('/api/auth/limits', { headers, data: { ...limits, devices: 1 } })).status()).toBe(200);
    await other.goto('/');
    await other.locator('#login-username').fill('ivanov');
    await other.locator('#login-password').fill(DEMO_PASSWORD);
    await other.locator('#login-form [type=submit]').click();
    await finishFactor(other, factorCode('ivanov'));
    const choices = other.getByRole('button', { name: 'Заменить', exact: true });
    await expect(choices).toHaveCount(2);
    await choices.first().click();
    await expect(choices).toHaveCount(1);
    await expect(other.getByText('Сеанс завершён. Для входа завершите ещё один.')).toBeVisible();
    expect((await other.request.get('/api/auth/me')).status()).toBe(401);
    expect((await third.request.get('/api/auth/me')).status()).toBe(200);
    await choices.click();
    await expect(other.locator('#app')).toBeVisible();
    expect((await third.request.get('/api/auth/me')).status()).toBe(401);
    expect((await page.request.get('/api/auth/me')).status()).toBe(401);
  } finally {
    await request.put('/api/auth/limits', { headers, data: limits });
    await other.close();
    await third.close();
  }
});

test('заявка на восстановление оставляет пользователя на экране входа', async ({ page }) => {
  await page.goto('/');
  const entry = page.locator('#security-entry');
  await entry.getByText('Забыли пароль или потеряли устройство?').click();
  await entry.getByLabel('Логин').fill('missing-user');
  const reply = page.waitForResponse('**/api/auth/recovery/request');
  await entry.getByRole('button', { name: 'Оставить запрос' }).click();
  expect((await reply).status()).toBe(202);
  await expect(page.locator('#login-form')).toBeVisible();
  await expect(entry.getByText('Активировать приглашение')).toBeVisible();
  await entry.getByText('Активировать приглашение').click();
  await entry.getByText('Отмена').click();
  await expect(entry.getByText('Забыли пароль или потеряли устройство?')).toBeVisible();
});

test('администратор сверяет контакт и выдаёт приглашение через карточку', async ({ page, browser, baseURL }) => {
  test.setTimeout(60000);
  await login(page, 'admin');
  const employee = await createEmployee(page.request);
  const modal = page.getByRole('dialog');
  await page.locator('#sidenav').getByRole('button', { name: 'Сотрудники', exact: true }).click();
  async function access() {
    await page.locator(`#view-employees [data-card="${employee.id}"]`).click();
    await modal.getByRole('button', { name: 'Доступ', exact: true }).click();
    await expect(modal.getByText('Доступ сотрудника')).toBeVisible();
  }
  const address = 'synthetic@example.org';
  const approved = [];
  await page.route('**/api/auth/contacts/request', route => route.fulfill({
    json: { version: 2, start: route.request().postDataJSON().channel === 'telegram' ? '/start synthetic' : null },
  }));
  await page.route('**/api/auth/contacts/' + employee.id + '/*', route => route.fulfill({
    json: { version: 2, value: route.request().url().endsWith('email') ? address : '123' },
  }));
  await page.route('**/api/auth/contacts/approve', route => {
    const { version, channel, employee_id, identity_checked } = route.request().postDataJSON();
    approved.push({ version, channel, employee_id, identity_checked });
    return route.fulfill({ json: { ok: true } });
  });
  await access();
  await modal.getByLabel('Рабочая почта').fill(address);
  await modal.getByText('Отправить письмо').click();
  await expect(modal).toBeHidden();
  await access();
  await modal.getByText('Привязать Telegram').click();
  await expect(modal.locator('code')).toHaveText('/start synthetic');
  await modal.getByRole('button', { name: 'Закрыть' }).click();
  for (const [channel, title] of [['email', 'Утвердить почту'], ['telegram', 'Утвердить Telegram']]) {
    await access();
    await modal.getByText(title).click();
    await expect(modal).toContainText(channel === 'email' ? address : '123');
    await modal.locator('input[name=identity]').check();
    await modal.locator('input[name=code]').fill('123456');
    await modal.getByRole('button', { name: 'Утвердить', exact: true }).click();
    await expect(modal).toBeHidden();
    expect(approved.at(-1)).toEqual({ version: 2, channel, employee_id: employee.id, identity_checked: true });
  }
  await access();
  await page.route('**/api/auth/invitations', route => route.fulfill({ json: { token: null, code: null } }), { times: 1 });
  const issued = page.waitForRequest('**/api/auth/invitations');
  await modal.getByText('Выдать приглашение').click();
  expect((await issued).postDataJSON()).toEqual({ employee_id: employee.id, personal: false, identity_checked: false });
  await expect(modal).toBeHidden();
  await access();
  await modal.locator('input[name=personal]').check();
  await modal.getByText('Выдать приглашение').click();
  await expect(page.locator('.toast.err').filter({ hasText: 'Проверьте личность' })).toBeVisible();
  await modal.locator('input[name=identity]').check();
  await modal.getByText('Выдать приглашение').click();
  await expect(modal.locator('code')).toHaveCount(2);
  await modal.getByRole('button', { name: 'Закрыть' }).click();
  await access();
  await modal.getByText('Отозвать').click();
  await expect(modal).toBeHidden();
  await access();
  await modal.getByText('Восстановить доступ').click();
  await modal.locator('select[name=purpose]').selectOption('both');
  await modal.locator('input[name=personal]').check();
  await modal.locator('input[name=identity]').check();
  await modal.locator('input[name=code]').fill(factorCode('admin'));
  await modal.getByRole('button', { name: 'Подтвердить', exact: true }).click();
  await expect(page.locator('.toast.err').filter({ hasText: 'Активация не завершена' })).toBeVisible();
  await expect(modal.getByText('Завершить проверку')).toHaveCount(0);
  const recipient = await browser.newPage({ baseURL });
  try {
    const proof = { employee_id: employee.id, personal: true, identity_checked: true };
    await activateByInvitation(recipient, page.request, proof, await adminHeaders(page.request));
  } finally {
    await recipient.close();
  }
  for (const title of ['Подтвердить', 'Завершить проверку']) {
    const button = modal.getByRole('button', { name: title, exact: true });
    await expect(button).toBeVisible();
    await modal.locator('input[name=identity]').check();
    await modal.locator('input[name=code]').fill(factorCode('admin'));
    await button.click();
  }
  await expect(modal.locator('code')).toHaveCount(1);
  await modal.getByRole('button', { name: 'Закрыть' }).click();
  await page.evaluate(() => window.navigate('settings'));
  await page.getByRole('button', { name: 'Ограничения доступа' }).click();
  await modal.getByRole('button', { name: 'Сохранить' }).click();
  await expect(modal).toBeHidden();
});

test('подстановка пароля и повторное подтверждение восстановления проверяются до запроса', async ({ page }) => {
  const pending = Promise.withResolvers();
  let writes = 0;
  await page.route('**/api/auth/recovery/complete', async route => {
    writes++;
    await pending.promise;
    await route.fulfill({ status: 422, json: { detail: 'Разрешение истекло' } });
  });
  await page.goto('/#recover=synthetic');
  const form = page.locator('#security-entry form');
  const field = form.locator('input[type=password]');
  const submit = form.locator('button[type=submit]');
  try {
    await field.evaluate(input => { input.value = 'неверная раскладка'; });
    await submit.click();
    await expect(form.getByRole('alert')).toBeVisible();
    expect(writes).toBe(0);
    await field.fill('Valid-ASCII-2026');
    await submit.click();
    await expect(submit).toBeDisabled();
    await submit.evaluate(button => button.form.requestSubmit(button));
  } finally { pending.resolve(); }
  await expect(page.locator('.toast.err').filter({ hasText: 'Разрешение истекло' })).toBeVisible();
  await expect(submit).toBeEnabled();
  expect(writes).toBe(1);
});

test('список сеансов обрабатывает ошибку чтения, завершение просмотра и выход с текущего устройства', async ({ page }) => {
  await login(page, 'ivanov');
  const rows = [true, false].map((current, i) => ({
    id: i + 1, current, impersonated: !current, created_at: new Date().toISOString(), last_activity_at: new Date().toISOString(),
  }));
  await page.route('**/api/auth/sessions', r => r.fulfill({ json: rows }));
  await page.route('**/api/auth/sessions', r => r.fulfill({ status: 409, json: { detail: 'Список изменился' } }), { times: 1 });
  await page.route(/\/api\/auth\/sessions\/\d+$/, r => {
    const id = Number(r.request().url().split('/').pop());
    expect(r.request().method()).toBe('DELETE');
    rows.splice(rows.findIndex(row => row.id === id), 1);
    return r.fulfill({ json: { ok: true } });
  });
  await page.evaluate(() => window.navigate('me'));
  const open = page.locator('#view-me').getByText('Активные сеансы');
  await open.click();
  await expect(page.locator('.toast.err').filter({ hasText: 'Список изменился' })).toBeVisible();
  await open.click();
  const cards = page.locator('#modal .kv');
  await cards.filter({ hasText: 'Как сотрудник' }).getByRole('button').click();
  await expect(cards).toHaveCount(1);
  expect(rows.map(r => r.id)).toEqual([1]);
  await Promise.all([page.waitForEvent('domcontentloaded'), cards.filter({ hasText: 'Этот сеанс' }).getByRole('button').click()]);
  expect(rows).toEqual([]);
});

test('выдача приглашений и проверка контактов доступны по отдельности', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => (await import('/static/js/modules/recovery.js')).employeeAccess(1, false));
  const modal = page.locator('#modal');
  await expect(modal.getByText('Подтверждение контактов')).toBeVisible();
  await expect(modal.getByText('Выдать приглашение')).toHaveCount(0);
  await page.context().clearCookies();
  await login(page, 'smirnov');
  await page.evaluate(async () => (await import('/static/js/modules/recovery.js')).employeeAccess(1, true));
  await expect(modal.getByText('Выдать приглашение')).toBeVisible();
  await expect(modal.getByText('Подтверждение контактов')).toHaveCount(0);
  await expect(modal.getByText('Восстановить доступ')).toHaveCount(0);
});

for (const status of [409, 503]) {
  test('возврат ко входу при отказе замены сеанса ' + status, async ({ page }) => {
    await page.route('**/api/auth/factor/status', r => r.fulfill({ json: { next: 'verify' } }), { times: 1 });
    await page.route('**/api/auth/factor/verify', r => r.fulfill({ json: {
      next: 'choose_session', sessions: [{ id: 41, created_at: new Date().toISOString(), last_activity_at: new Date().toISOString() }],
    } }));
    await page.route('**/api/auth/sessions/replace', r => r.fulfill({ status, json: { detail: 'Выбор недоступен' } }));
    await page.goto('/');
    await page.locator('#factor-code').fill('000000');
    await page.locator('#factor-form [type=submit]').click();
    const replace = page.getByRole('button', { name: 'Заменить', exact: true });
    await replace.click();
    if (status === 409) {
      await expect(replace).toHaveCount(0);
      await expect(page.locator('#security-entry')).toContainText('Повторите вход');
    } else {
      await expect(page.locator('.toast.err')).toContainText('Выбор недоступен');
      await expect(replace).toBeEnabled();
    }
    await page.locator('#security-entry').getByRole('button', { name: 'Вернуться ко входу' }).click();
    await expect(page.locator('#login-form')).toBeVisible();
    await expect(page.locator('#app')).toBeHidden();
  });
}
