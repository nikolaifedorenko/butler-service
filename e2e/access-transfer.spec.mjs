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
