import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('группа особенностей, привязка и снятие с сохранением после ошибки', async ({ page }) => {
  await login(page, 'admin');
  const version = { id: 4, rev: 7, status: 'published', valid_from: '2020-01-01' };
  const flag = { id: 3, title: 'Парк', color: '#abcd12', sort_order: 10, archived: false, group_id: null };
  const snapshot = { version, categories: [], groups: [], units: [], flags: [flag], flag_groups: [], kinds: [] };
  const base = '/api/stays/fund';
  const writes = [];
  await page.route('**/api/stays/fund**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice(base.length);
    if (req.method() === 'GET') {
      return route.fulfill({ json: { '': {}, '/versions': [version], '/snapshot': snapshot }[path] });
    }
    const body = req.postDataJSON();
    writes.push([req.method(), path, body]);
    if (path === '/flag-groups') snapshot.flag_groups.push({ ...body, id: 8 });
    if (path === '/flags/3') Object.assign(flag, body);
    if (path === '/flag-groups/8') {
      if (req.method() === 'PUT') Object.assign(snapshot.flag_groups[0], body);
      else if (flag.group_id) return route.fulfill({ status: 409, json: { detail: 'Группа занята' } });
      else snapshot.flag_groups = [];
    }
    return route.fulfill({ json: { id: 8 } });
  });
  await page.goto('/#/settings/stays_fund');
  const click = selector => page.locator(selector).click();
  const save = () => click('#modal [data-save]');
  await click('#fund-flags-dict');
  await click('#fg-add');
  await page.fill('#fg-title', 'Вид');
  await page.fill('#fg-symbol', 'В');
  await page.check('#fg-required');
  await page.uncheck('#fg-multiple');
  await save();
  await click('[data-fg-edit="8"]');
  expect(writes[0]).toEqual(['POST', '/flag-groups', { title: 'Вид', symbol: 'В', required: true,
    multiple: false, show: true, color: '#3b6fd8', sort_order: 100 }]);
  await page.uncheck('#fg-show');
  await page.check('#fg-multiple');
  await page.uncheck('#fg-required');
  await save();
  await click('[data-ff-edit="3"]');
  expect(writes[1]).toEqual(['PUT', '/flag-groups/8', expect.objectContaining({ show: false, multiple: true, required: false })]);
  await page.selectOption('#ff-group', '8');
  await save();
  await click('[data-fg-del="8"]');
  await expect(page.locator('#toast-host')).toContainText('Группа занята');
  await click('[data-ff-edit="3"]');
  await expect(page.locator('#ff-group')).toHaveValue('8');
  await page.selectOption('#ff-group', '');
  await save();
  await click('[data-fg-del="8"]');
  await expect(page.locator('[data-fg-edit="8"]')).toHaveCount(0);
  expect(writes[4]).toEqual(['PUT', '/flags/3', expect.objectContaining({ group_id: null })]);
});
