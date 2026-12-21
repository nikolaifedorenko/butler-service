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
  await click('#fund-tools > summary');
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

test('карточки особенностей показывают правила, номера, старые флаги и архив без создания черновика', async ({ page }) => {
  await login(page, 'admin');
  const version = { id: 7, status: 'published', valid_from: '2026-01-01', rev: 1 };
  const group = { id: 4, title: 'Вид', symbol: '☀', color: '#406481', multiple: false, required: true, show: true };
  const old = { id: 1, title: 'Балкон', group_id: null, color: '#abcdef', archived: false };
  const snapshot = { version, kinds: [], categories: [], groups: [], flag_groups: [group],
    units: [{ id: 3, label: '201', flags: [1, 2], path: [] }],
    flags: [old, { ...old, id: 2, title: 'Парк', group_id: 4 }] };
  const writes = [];
  await page.route('**/api/stays/fund**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice('/api/stays/fund'.length);
    if (req.method() === 'GET') {
      return route.fulfill({ json: { '': {}, '/versions': [version], '/snapshot': snapshot }[path] });
    }
    const body = req.postDataJSON();
    writes.push([req.method(), path, body]);
    if (path === '/flags') snapshot.flags.push({ ...body, id: 5, archived: false });
    if (path === '/flags/1/archive') old.archived = body.archived;
    return route.fulfill({ json: { id: 5 } });
  });
  await page.goto('/#/settings/stays_fund');
  await page.locator('[data-fund-tab=directories]').click();
  await expect(page.locator('#fund-tab-body h2')).toHaveText(['Типы размещения', 'Категории']);
  await expect(page.locator('#fund-kind-add')).toBeVisible();
  await page.locator('[data-fund-tab=tree]').click();
  await expect(page.locator('#fund-tree-step')).toContainText('Пока нет разделов');
  await page.locator('[data-fund-tab=features]').click();
  const step = page.locator('#fund-feature-step');
  const card = step.locator('[data-feature-group="4"]');
  await expect(step).toContainText('сразу');
  await expect(card).toContainText('☀ Вид');
  await expect(card).toContainText('Одно значение · обязательно · видно на карточках');
  await expect(card.locator('[data-ff-edit="2"]')).toHaveText('Парк 1');
  await expect(step.locator('[data-feature-group=""]')).toContainText('Балкон');
  await card.locator('[data-new-feature]').click();
  await expect(page.locator('#ff-group')).toHaveValue('4');
  await page.fill('#ff-title', 'Сад');
  await page.locator('#modal [data-save]').click();
  await expect(card.locator('[data-ff-edit="5"]')).toHaveText('Сад 0');
  await step.locator('[data-ff-edit="1"]').click();
  await page.locator('#modal [data-ff-arch="1"]').click();
  await expect(step.locator('[data-ff-edit="1"]')).toContainText('архив');
  await step.locator('[data-ff-edit="1"]').click();
  await page.locator('#modal [data-ff-arch="1"]').click();
  await expect(step.locator('[data-ff-edit="1"]')).toHaveText('Балкон 1');
  expect(writes).toEqual([
    ['POST', '/flags', expect.objectContaining({ title: 'Сад', group_id: 4 })],
    ['PUT', '/flags/1/archive', { archived: true }],
    ['PUT', '/flags/1/archive', { archived: false }],
  ]);
});

test('быстрый тип сохраняется сразу, дата запрашивается только при создании категории или раздела', async ({ page }) => {
  await login(page, 'admin');
  const version = { id: 1, rev: 1, status: 'published', valid_from: '2026-01-01' };
  const snap = { version, flags: [], groups: [], flag_groups: [], categories: [], units: [],
    kinds: [{ id: 6, title: 'апартаменты', archived: true }] };
  const writes = [];
  await page.route('**/api/stays/fund**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice('/api/stays/fund'.length);
    if (req.method() === 'GET') {
      return route.fulfill({ json: { '': {}, '/versions': [version], '/snapshot': snap }[path] });
    }
    writes.push([path, req.postDataJSON()]);
    if (path === '/kinds') snap.kinds.push({ ...req.postDataJSON(), id: 7 });
    return route.fulfill({ json: { id: 7 } });
  });
  await page.goto('/#/settings/stays_fund');
  await page.locator('[data-fund-tab=directories]').click();
  await expect(page.locator('[data-start-category]')).toBeDisabled();
  await expect(page.getByRole('button', { name: '+ Апартаменты', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '+ Номера', exact: true }).click();
  await expect(page.locator('[data-fund-kind="7"]')).toContainText('Номера');
  await page.locator('[data-start-category]').click();
  await expect(page.locator('#fd-date')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('[data-fund-tab=tree]').click();
  await page.locator('[data-start-section]').click();
  await expect(page.locator('#fd-date')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('[data-fund-tab=features]').click();
  await page.locator('[data-new-group]').click();
  await expect(page.locator('#fg-title')).toBeVisible();
  await expect(page.locator('#fd-date')).toHaveCount(0);
  expect(writes).toEqual([['/kinds', { title: 'Номера', expanded: false, sort_order: 100 }]]);
});

test('перенос раздела в структуре V2 обновляет путь, исключает цикл и задаёт раздел серии', async ({ page }) => {
  await login(page, 'admin');
  const version = { id: 1, rev: 1, status: 'draft', valid_from: '2099-01-01' };
  const groups = ['Корпус', 'Крыло'].map((title, i) => ({ title, id: i + 1, path: [i + 1], parent_id: null }));
  const snap = { version, flags: [], groups, flag_groups: [], categories: [{ id: 4, title: 'Люкс', code: 'STE' }],
    units: [], kinds: [] };
  const writes = [];
  await page.route('**/api/stays/fund**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice('/api/stays/fund'.length);
    if (req.method() === 'GET') {
      return route.fulfill({ json: { '': {}, '/versions': [version], '/snapshot': snap,
        '/draft/diff': { units: [], groups: [], categories: [], flags: [] } }[path] });
    }
    const body = req.postDataJSON();
    writes.push([path, body]);
    if (path === '/draft/groups/2') Object.assign(groups[1], { parent_id: body.parent_id, path: [body.parent_id, 2] });
    return route.fulfill({ json: { id: 2, rev: ++version.rev } });
  });
  await page.goto('/#/settings/stays_fund');
  await page.locator('[data-fund-tab=tree]').click();
  const wing = page.locator('[data-fund-node="2"]');
  await wing.dragTo(page.locator('[data-fund-node="1"]'));
  await expect(wing).toContainText('Корпус / Крыло');
  await page.locator('[data-edit-node="1"]').click();
  await expect(page.locator('#fg-parent option')).toHaveCount(1);
  await page.keyboard.press('Escape');
  await page.locator('[data-add-inside="2"]').click();
  await expect(page.locator('#fg-parent')).toHaveValue('2');
  await page.keyboard.press('Escape');
  await page.locator('[data-add-rooms="2"]').click();
  await expect(page.locator('[data-fund-series-form] [name=node]')).toHaveValue('2');
  expect(writes).toEqual([['/draft/groups/2', { draft_id: 1, rev: 1, title: 'Крыло', parent_id: 1, sort_order: 10 }]]);
});
