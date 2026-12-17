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
