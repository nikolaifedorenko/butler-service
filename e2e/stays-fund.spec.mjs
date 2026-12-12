import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const base = '/api/stays/fund';
const click = (page, selector) => page.locator(selector).click();
const save = page => click(page, '[role=dialog] [data-save]');
const confirm = page => click(page, '[role=dialog] [data-yes]');
const notice = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const target = { draft_id: 3, rev: 7 };
const file = name => ({ name, mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  buffer: Buffer.from(name) });
const resetPreview = { counts: { units: 4 }, will_load: { units: 2 }, detached_tasks: 1,
  warnings: ['Проверьте состав фонда'], fingerprint: 'test-fingerprint' };

// Запросы к фонду замкнуты на данные страницы. Никакие изменения, включая замену
// базы из Excel, не должны дойти даже до общего тестового сервера.
async function openFund(page, editing = true) {
  await login(page, 'admin');
  const current = { id: 1, status: 'published', valid_from: '2020-01-01', rev: 1 };
  const future = { id: 2, status: 'published', valid_from: '2094-09-01', rev: 2 };
  const draft = { id: 3, status: 'draft', valid_from: '2094-05-01', rev: 7 };
  const versions = editing ? [current, future, draft] : [current, future];
  const snapshot = {
    groups: [11, 12].map(id => ({ id, title: 'Корпус ' + id, path: [id], parent_id: null, sort_order: id, escorted: false })),
    units: [21, 22].map(id => ({ id, label: 'А' + id, floor: '2', category_id: 31, group_id: 11, path: [11], flags: [] })),
    categories: [31, 32].map(id => ({ id, code: 'C' + id, title: 'Категория ' + id, kind_id: 41,
      weight: 1, escorted: false, sort_order: id })),
    kinds: [{ id: 41, title: 'Номер', expanded: true, archived: false, sort_order: 10 }],
    flags: [{ id: 51, title: 'Балкон', color: '#123456', archived: false, sort_order: 10 }],
  };
  const diff = { units: [], groups: [], flags: [], categories: [] };
  const writes = [];
  const actions = new Map();
  const state = { draft, versions, snapshot, diff, writes, actions, production: false };
  await page.route('**/api/stays/fund**', async route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice(base.length);
    const key = req.method() + ' ' + path + url.search;
    if (req.method() !== 'GET') writes.push(req);
    if (actions.has(key)) return actions.get(key)(route);
    if (req.method() === 'GET') {
      if (!path) return route.fulfill({ json: { in_production: state.production } });
      if (path === '/versions') return route.fulfill({ json: versions });
      if (path === '/draft/diff') return route.fulfill({ json: diff });
      if (path === '/snapshot') {
        const version = versions.find(v => v.id === Number(url.searchParams.get('version_id'))) || current;
        return route.fulfill({ json: { ...snapshot, version } });
      }
    }
    return route.fulfill({ status: 400, json: { detail: 'Неожиданный запрос ' + key } });
  });
  await page.goto('/#/settings/stays_fund');
  await expect(page.locator('#fund-view')).toHaveValue(editing ? 'draft' : 'current');
  return state;
}

async function pickBoth(page) {
  await click(page, '[data-fund-pick="21"]');
  await expect(page.locator('#fund-merge')).toHaveText('Объединить (1)');
  await click(page, '[data-fund-pick="22"]');
  await expect(page.locator('#fund-merge')).toBeEnabled();
}

test('повтор частичного переноса продолжает с первого несохранённого объекта', async ({ page }) => {
  const { actions, writes, draft } = await openFund(page);
  for (const id of [21, 22]) actions.set('PUT /draft/units/' + id, route => {
    if (writes.length === 2) return route.fulfill({ status: 422, json: { detail: 'Ошибка второго объекта' } });
    return route.fulfill({ json: { id, rev: ++draft.rev } });
  });
  await pickBoth(page);
  await click(page, '#fund-move');
  await page.locator('#fu-group').selectOption('12');
  await save(page);
  await notice(page, 'Ошибка второго объекта');
  await save(page);
  await notice(page, 'Узел изменён');
  expect(writes.map(r => [new URL(r.url()).pathname.split('/').at(-1), r.postDataJSON().rev])).toEqual([
    ['21', 7], ['22', 8], ['22', 8],
  ]);
  for (const req of writes) expect(req.postDataJSON()).toMatchObject({ draft_id: 3, group_id: 12, floor: '2' });
});

test('удаление будущей версии недоступно после ошибки предпросмотра', async ({ page }) => {
  const { actions } = await openFund(page);
  actions.set('DELETE /versions/2?published=1&preview=1', route =>
    route.fulfill({ status: 503, json: { detail: 'Предпросмотр недоступен' } }));
  await click(page, '[data-fund-vdel="2"]');
  await notice(page, 'Предпросмотр недоступен');
  await expect(page.locator('[role=dialog] [data-save]')).toBeDisabled();
});

async function selectReset(page) {
  await click(page, '#fund-upload');
  await page.locator('#fu-mode').selectOption('reset');
  await page.locator('#fu-file').setInputFiles(file('first.xlsx'));
}

test('смена файла во время проверки отменяет прежний предпросмотр замены', async ({ page }) => {
  const { actions, writes } = await openFund(page, false);
  const pending = Promise.withResolvers();
  actions.set('POST /reset?preview=1', async route => {
    await pending.promise;
    await route.fulfill({ json: resetPreview });
  });
  await selectReset(page);
  await click(page, '#fu-go');
  await expect.poll(() => writes.length).toBe(1);
  await page.locator('#fu-file').setInputFiles(file('second.xlsx'));
  pending.resolve();
  await expect(page.locator('#loading')).toBeHidden();
  await expect(page.locator('#fu-go')).toHaveText('Проверить');
  await expect(page.locator('#fu-word')).toHaveCount(0);
});
