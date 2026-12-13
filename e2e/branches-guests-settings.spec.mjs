import { expect, test } from './fixtures.mjs';
import { click, prepare, toast } from './visits.mjs';

test.beforeEach(async ({ page }) => { await prepare(page); });

test('пустые справочники сопровождения и очистка даты не теряют текущие правила', async ({ page }) => {
  const data = await (await page.request.get('/api/stays/fund')).json();
  await page.route('**/api/stays/fund', r => r.fulfill({ json: { ...data, vip_codes: [], labels: [], staff: null } }));
  await page.route('**/api/stays/escorts/seed', r => r.fulfill({ json: { added: 0 } }));
  await page.goto('/#/settings/stays_escort');
  await expect(page.locator('#st-body')).toContainText('Нет сотрудников');
  await expect(page.locator('#se-codes-table')).toContainText('Кодов пока нет');
  const date = page.locator('#se-date');
  const current = await date.inputValue();
  const [req] = await Promise.all([page.waitForRequest('**/api/stays/fund/snapshot?*'), date.clear()]);
  expect(new URL(req.url()).searchParams.get('date')).toBe(current);
  await click(page, '#se-seed');
  await toast(page, 'Новых батлеров не найдено');
  await page.goto('/#/settings/stays_labels');
  await expect(page.locator('#st-body')).toContainText('Меток пока нет');
});

for (const [screen, selector, path, key, edit, item] of [
  ['escort', 'code', 'vip-codes', 'vip_codes', '#vc-title', { code: '09', title: 'Партнёр', factor: 2, sort_order: 3 }],
  ['fields', 'fl', 'fields', 'fields', '#sfl-title', { title: 'Питание', code: 'meal', target: 'guest', kind: 'text', choices: [], sort_order: 5 }],
  ['labels', 'lb', 'labels', 'labels', '#slb-title', { title: 'Встреча', color: '#2357ac' }],
]) {
  test('переименование в справочнике не создаёт дубликат — ' + item.title, async ({ page }) => {
    const data = await (await page.request.get('/api/stays/fund')).json();
    data[key] = [{ ...item, id: 907 }];
    await page.route('**/api/stays/fund', r => r.fulfill({ json: data }));
    const url = '**/api/stays/' + path + '/907';
    await page.route(url, r => {
      data[key] = [{ ...data[key][0], ...r.request().postDataJSON() }];
      return r.fulfill({ json: data[key][0] });
    });
    await page.goto('/#/settings/stays_' + screen);
    await click(page, '[data-' + selector + '-edit="907"]');
    await page.locator(edit).fill(item.title + ' 2');
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
    expect(req.method()).toBe('PUT');
    expect(req.postDataJSON()).toMatchObject({ title: item.title + ' 2' });
    await expect(page.locator('#st-body')).toContainText(item.title + ' 2');
    await expect(page.locator('[data-' + selector + '-edit]')).toHaveCount(1);
  });
}
