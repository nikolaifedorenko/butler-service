import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('Передача после конфликта и доступ в открытой вкладке', async ({ page, browser }) => {
  await login(page, 'admin');
  const { users } = await (await page.request.get('/api/access')).json();
  const source = users.find(u => u.username === 'ivanov');
  const recipient = users.find(u => u.username === 'kuznetsova');
  const grants = (user, values) => page.evaluate(async ({ id, values }) => {
    const { api } = await import('/static/js/core.js');
    await api('/api/access/users/' + id + '/grants', { method: 'PUT', body: { grants: values } });
  }, { id: user.id, values });
  const other = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await grants(source, { ...source.grants, 'stays.view': 'allow', 'stays.occupancy': 'allow' });
    await grants(recipient, { ...recipient.grants, 'stays.view': 'deny' });
    await login(other, source.username);
    await page.goto('/#/settings/access/users');
    await page.locator('#transfer-source').selectOption(String(source.id));
    await page.locator('#transfer-recipient').selectOption(String(recipient.id));
    await page.locator('#transfer-action').selectOption('transfer');
    await page.locator('[name=keys][value="stays.view"]').check();
    await page.locator('#transfer-preview').click();
    const apply = page.locator('#transfer-apply');
    await expect(apply).toBeDisabled();
    await page.locator('[name=confirmed]').check();
    await grants(recipient, { ...recipient.grants, 'stays.view': 'deny', 'cars.view': 'allow' });
    await Promise.all([page.waitForResponse('**/transfers/preview'), apply.click()]);
    await expect(apply).toBeDisabled();
    await page.locator('[name=confirmed]').check();
    await Promise.all([page.waitForResponse('**/transfers/apply'), apply.click()]);
    expect((await other.request.get('/api/stays/reservations/1/card')).status()).toBe(403);
    expect((await other.request.get('/api/stays/board/units?first=2026-12-17&last=2026-12-17')).status()).toBe(200);
  } finally {
    await other.close();
    await grants(source, source.grants);
    await grants(recipient, recipient.grants);
  }
});

test('Копирование сбрасывает просмотр при смене выбора и показывает ошибки', async ({ page }) => {
  await login(page, 'admin');
  const { users } = await (await page.request.get('/api/access')).json();
  const id = name => String(users.find(u => u.username === name).id);
  await page.goto('/#/settings/access/users');
  const source = page.locator('#transfer-source');
  const recipient = page.locator('#transfer-recipient');
  const preview = page.locator('#transfer-preview');
  const apply = page.locator('#transfer-apply');
  const key = page.locator('[name=keys][value="stays.edit"]');
  await source.selectOption(id('smirnov'));
  await recipient.selectOption(id('smirnov'));
  await key.check();
  await expect(preview).toBeDisabled();
  await recipient.selectOption(id('ivanov'));
  await expect(page.locator('#transfer-action')).toHaveValue('copy');
  const previewUrl = '**/transfers/preview', applyUrl = '**/transfers/apply';
  const fail = detail => route => route.fulfill({ status: 403, json: { detail } });
  await page.route(previewUrl, fail('Просмотр недоступен'), { times: 1 });
  await preview.click();
  await expect(page.locator('.transfer-result [role=alert]')).toHaveText('Просмотр недоступен');
  await expect(apply).toHaveCount(0);

  const delayed = async (url, button, respond) => {
    const pending = Promise.withResolvers();
    await page.route(url, route => pending.resolve(route), { times: 1 });
    await button.click();
    const held = await pending.promise;
    await recipient.selectOption(id('kuznetsova'));
    const [response] = await Promise.all([page.waitForResponse(url), respond(held)]);
    await response.finished();
    await expect(page.locator('#loading')).toBeHidden();
    await expect(page.locator('.transfer-result')).toBeEmpty();
    await expect(apply).toHaveCount(0);
    await recipient.selectOption(id('ivanov'));
  };
  await delayed(previewUrl, preview, route => route.continue());
  await delayed(previewUrl, preview, fail('Запоздалая ошибка просмотра'));
  await preview.click();
  await expect(apply).toBeEnabled();
  await expect(page.locator('.transfer-result')).toContainText('личное разрешение');
  await page.route(applyUrl, fail('Копирование отклонено'), { times: 1 });
  await apply.click();
  await expect(page.getByText('Копирование отклонено')).toBeVisible();
  await expect(apply).toBeEnabled();
  await delayed(applyUrl, apply, fail('Устаревший отказ записи'));
  await expect(page.getByText('Устаревший отказ записи')).toHaveCount(0);
  await preview.click();
  await expect(apply).toBeEnabled();
  await delayed(applyUrl, apply, route => route.fulfill({ json: { ok: true } }));
  await expect(recipient).toHaveValue(id('ivanov'));
  await source.selectOption('');
  await expect(preview).toBeDisabled();
  await expect(key).toHaveCount(0);
});

test('Делегат может править права вручную, но не переносить их или менять политику', async ({ page, browser, baseURL }) => {
  const admin = await browser.newPage({ baseURL });
  await login(admin, 'admin');
  const { users } = await (await admin.request.get('/api/access')).json();
  const delegate = users.find(user => user.username === 'smirnov');
  const assign = grants => admin.evaluate(async ({ id, grants }) => {
    const { api } = await import('/static/js/core.js');
    await api('/api/access/users/' + id + '/grants', { method: 'PUT', body: { grants } });
  }, { id: delegate.id, grants });
  try {
    await assign({ ...delegate.grants, 'access.manage': 'allow' });
    await login(page, delegate.username);
    await page.goto('/#/settings/access/users');
    await expect(page.locator('#ac-body [data-u]').first()).toBeVisible();
    await expect(page.locator('#transfer-source')).toHaveCount(0);
    await expect(page.locator('[data-st=security]')).toHaveCount(0);
    expect((await page.request.get('/api/access/password-policy')).status()).toBe(403);
  } finally {
    await assign(delegate.grants);
    await admin.close();
  }
});
