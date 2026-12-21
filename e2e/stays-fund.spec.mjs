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
  await click(page, '[data-fund-tab=units]');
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
  await click(page, '#fund-tools > summary');
  actions.set('DELETE /versions/2?published=1&preview=1', route =>
    route.fulfill({ status: 503, json: { detail: 'Предпросмотр недоступен' } }));
  await click(page, '[data-fund-vdel="2"]');
  await notice(page, 'Предпросмотр недоступен');
  await expect(page.locator('[role=dialog] [data-save]')).toBeDisabled();
});

async function selectReset(page) {
  await click(page, '[data-fund-tab=excel]');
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

// Сверяем метод, адрес и тело каждой попытки, включая ревизию черновика.
async function retry(page, state, key, submit, body, result, success) {
  const sent = [];
  const error = 'Отказ операции ' + key;
  state.actions.set(key, route => {
    sent.push(route.request());
    if (sent.length === 1) return route.fulfill({ status: 409, json: { detail: error } });
    return route.fulfill({ json: typeof result === 'function' ? result() : result });
  });
  await submit();
  await notice(page, error);
  await submit();
  if (success) await notice(page, success);
  await expect.poll(() => sent.length).toBe(2);
  if (body) for (const req of sent) expect(req.postDataJSON()).toEqual(body);
}

const approve = (page, selector) => async () => {
  await click(page, selector);
  await confirm(page);
};

test('новый объект сохраняет категорию, этаж, узел и выбранный флаг', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=units]');
  await click(page, '#fund-unit-add');
  await page.locator('#fu-label').fill('Б1');
  await page.locator('#fu-cat').selectOption('32');
  await page.locator('#fu-group').selectOption('12');
  await page.locator('#fu-floor').fill('3');
  await page.getByRole('dialog').locator('label').filter({ hasText: 'Балкон' }).click();
  const fields = { label: 'Б1', category_id: 32, group_id: 12, floor: '3', flags: [51] };
  await retry(page, state, 'POST /draft/units', () => save(page), { ...target, ...fields }, () => {
    state.snapshot.units.push({ ...fields, id: 23, path: [12] });
    state.diff.units.push({ id: 23, kind: 'added', before: {}, after: fields });
    return { id: 23, rev: ++state.draft.rev };
  }, 'Объект сохранён');
  await expect(page.locator('[data-fund-unit="23"]')).toContainText('новый');
  await click(page, '[data-fund-edit="23"]');
  await expect(page.locator('[data-fu-flag="51"]')).toBeChecked();
  await page.locator('#fu-group').selectOption('');
  await retry(page, state, 'PUT /draft/units/23', () => save(page),
    { ...fields, ...target, group_id: null, rev: 8 }, { rev: 9, id: 23 }, 'Объект сохранён');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('выведенный объект остаётся в списке изменений без кнопок редактирования', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=units]');
  await retry(page, state, 'DELETE /draft/units/21?draft_id=3&rev=7',
    approve(page, '[data-fund-retire="21"]'), null, () => {
      const before = state.snapshot.units.shift();
      state.diff.units.push({ id: 21, kind: 'retired', before, after: {} });
      return { rev: ++state.draft.rev };
    }, 'Объект выведен');
  const row = page.locator('[data-fund-unit="21"]');
  await expect(row).toContainText('выведен с 01.05');
  await expect(row.locator('button, input')).toHaveCount(0);
  await expect(page.locator('#fund-draft-bar')).toContainText('Объект А21 — выведен');
});

test('разделение сохраняет параметры оставшихся частей после удаления средней', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=units]');
  await click(page, '[data-fund-split="21"]');
  await click(page, '#sp-add');
  await page.locator('[data-sp-label="2"]').fill('Б');
  await page.locator('#sp-cat-2').selectOption('32');
  await page.locator('#sp-group-2').selectOption('');
  await click(page, '[data-sp-del="1"]');
  await expect(page.locator('.fund-part')).toHaveCount(2);
  await expect(page.locator('[data-sp-label="1"]')).toHaveValue('Б');
  await retry(page, state, 'POST /draft/units/21/split', () => save(page), { ...target, parts: [
    { label: 'А21-1', category_id: 31, group_id: 11, floor: '2' },
    { label: 'Б', category_id: 32, group_id: null, floor: '2' },
  ] }, { ids: [24, 25], rev: 8 }, 'Разделено на 2');
});

test('объединение разных категорий показывает предупреждение и сбрасывает выбор', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=units]');
  Object.assign(state.snapshot.units[1], { category_id: 32, group_id: 12, path: [12], floor: '3' });
  await pickBoth(page);
  await click(page, '#fund-merge');
  await expect(page.getByRole('dialog')).toContainText('категория, узел, этаж');
  await page.locator('#fm-cat').selectOption('32');
  await page.locator('#fm-group').selectOption('12');
  await retry(page, state, 'POST /draft/units/merge', () => save(page), {
    ...target, unit_ids: [21, 22], label: 'А21А22', category_id: 32, group_id: 12, floor: '2',
  }, { id: 25, rev: 8 }, 'Объекты объединены');
  await expect(page.locator('#fund-merge')).toBeDisabled();
  await expect(page.locator('#fund-move')).toBeDisabled();
});

test('переименование не сбрасывает этаж, категорию и узел', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=units]');
  await click(page, '[data-fund-relabel="21"]');
  await page.locator('#fu-label').fill('А99');
  await retry(page, state, 'PUT /draft/units/21', () => save(page), {
    ...target, label: 'А99', category_id: 31, group_id: 11, floor: '2', flags: [],
  }, { id: 21, rev: 8 }, 'Номер изменён');
});

test('отказ массовой установки флага возвращает галочку, повтор отмечает объекты узла', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  await click(page, '[data-fund-node="11"]');
  await expect(page.locator('#fund-node-retire')).toBeVisible();
  const all = page.locator('[data-fund-flag-all="51"]');
  await retry(page, state, 'PUT /draft/flags', async () => {
    await expect(all).not.toBeChecked();
    await all.locator('..').click();
  }, { ...target, flag_id: 51, unit_ids: [21, 22], value: true }, () => {
    for (const u of state.snapshot.units) u.flags = [51];
    state.diff.flags.push({ id: 21, before: { flags: [] }, after: { flags: [51] } });
    return { rev: ++state.draft.rev };
  });
  await expect(page.locator('[data-fund-flag]:checked')).toHaveCount(2);
  await expect(page.locator('#fund-draft-bar')).toContainText('+Балкон');
  await page.locator('#fund-view').selectOption('current');
  await expect(page.locator('[data-fund-flag]').first()).toBeDisabled();
  await expect(all).toHaveCount(0);
});

test('категория сохраняет вес, вид и сопровождение в черновике', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=directories]');
  await click(page, '#fund-cat-add');
  await page.locator('#fc-code').fill('V');
  await page.locator('#fc-title').fill('Вилла');
  await page.locator('#fc-kind').selectOption('41');
  await page.locator('#fc-weight').fill('2');
  await page.locator('#fc-escorted').locator('..').click();
  const fields = { code: 'V', title: 'Вилла', weight: 2, kind_id: 41, sort_order: 100, escorted: true };
  await retry(page, state, 'POST /draft/categories', () => save(page), { ...fields, ...target }, () => {
    state.snapshot.categories.push({ id: 33, ...fields });
    state.diff.categories.push({ id: 33, kind: 'added', before: {}, after: fields });
    return { id: 33, rev: ++state.draft.rev };
  }, 'Категория сохранена');
  await expect(page.locator('[data-fund-cat="33"]')).toContainText('новая');
  await click(page, '[data-fund-cat-edit="33"]');
  await expect(page.locator('#fc-escorted')).toBeChecked();
  await page.locator('#fc-sort').fill('5');
  await retry(page, state, 'PUT /draft/categories/33', () => save(page),
    { ...fields, ...target, rev: 8, sort_order: 5 }, { id: 33, rev: 9 }, 'Категория сохранена');
});

for (const [entity, id, selector, text] of [
  ['categories', 32, '[data-fund-cat-retire="32"]', 'Категория выведена'],
  ['groups', 12, '#fund-node-retire', 'Узел выведен'],
]) {
  test('вывод из фонда с проверкой ревизии — ' + text, async ({ page }) => {
    const state = await openFund(page);
    if (entity === 'groups') await click(page, '[data-fund-tab=flags]');
    await click(page, entity === 'groups' ? '[data-fund-node="12"]' : '[data-fund-tab=directories]');
    await retry(page, state, 'DELETE /draft/' + entity + '/' + id + '?draft_id=3&rev=7',
      approve(page, selector), null, () => {
        state.snapshot[entity] = state.snapshot[entity].filter(row => row.id !== id);
        return { rev: ++state.draft.rev };
      }, text);
    await expect(page.locator(selector)).toHaveCount(0);
  });
}

for (const flag of [true, false]) {
  const type = flag ? 'флага' : 'вида';
  const path = flag ? '/flags' : '/kinds';
  const prefix = flag ? 'ff' : 'fk';
  const id = flag ? 52 : 42;
  const title = flag ? 'Терраса' : 'Апартаменты';
  const fields = { title, sort_order: 100, ...(flag ? { color: '#3b6fd8' } : { expanded: false }) };
  const attr = flag ? 'data-ff-' : 'data-fund-kind-';
  const button = action => '[' + attr + action + '="' + id + '"]';
  test('создание, изменение, архив и удаление ' + type + ' без черновика', async ({ page }) => {
    const state = await openFund(page, false);
    const list = flag ? state.snapshot.flags : state.snapshot.kinds;
    const record = { id, ...fields, archived: false };
    if (flag) await click(page, '#fund-tools > summary');
    await click(page, flag ? '#fund-flags-dict' : '[data-fund-tab=directories]');
    await click(page, flag ? '#ff-add' : '#fund-kind-add');
    await page.locator('#' + prefix + '-title').fill(title);
    await retry(page, state, 'POST ' + path, () => save(page), fields, () => {
      list.push(record);
      return { id };
    }, flag ? 'Флаг сохранён' : 'Вид сохранён');
    await click(page, button('edit'));
    await expect(page.locator('#' + prefix + '-title')).toHaveValue(title);
    await page.locator('#' + prefix + '-sort').fill('6');
    await retry(page, state, 'PUT ' + path + '/' + id, () => save(page), { ...fields, sort_order: 6 }, () => {
      record.sort_order = 6;
      return { id };
    });
    await retry(page, state, 'PUT ' + path + '/' + id + '/archive', () => click(page, button('arch')),
      { archived: true }, () => {
        record.archived = true;
        return { id };
      });
    await expect(page.locator(button('arch'))).toHaveText('Из архива');
    await retry(page, state, 'DELETE ' + path + '/' + id,
      flag ? () => click(page, button('del')) : approve(page, button('del')), null, () => {
        list.splice(list.indexOf(record), 1);
        return { id };
      }, flag ? 'Флаг удалён' : 'Вид удалён');
    await expect(page.locator(button('del'))).toHaveCount(0);
    await expect(page.locator('#fund-draft-bar')).toHaveCount(0);
  });
}

test('переключение между историей и черновиком не меняет адрес удаления', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '#fund-tools > summary');
  await click(page, '[data-fund-open="2"]');
  await expect(page.locator('#fund-view')).toHaveValue('v:2');
  await click(page, '#fund-draft-open');
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  await page.locator('#fund-view').selectOption('v:1');
  await expect(page.locator('#fund-draft-open')).toBeVisible();
  await click(page, '[data-fund-open="3"]');
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  await retry(page, state, 'DELETE /versions/3?rev=7', approve(page, '[data-fund-vdel="3"]'), null, () => {
    state.versions.pop();
    return { ok: true };
  }, 'Черновик удалён');
  await expect(page.locator('#fund-view')).toHaveValue('current');
  await expect(page.locator('#fund-new-draft')).toBeVisible();
});

test('после отказа из-за овербукинга удалить версию можно лишь после новой проверки', async ({ page }) => {
  const state = await openFund(page, false);
  await click(page, '#fund-tools > summary');
  const url = 'DELETE /versions/2?published=1';
  const preview = { preview: true, result: {}, diff: {}, overbook_refused: 'Не хватает мест' };
  state.actions.set(url + '&preview=1', route => route.fulfill({ json: preview }));
  state.actions.set(url, route => {
    state.versions.pop();
    return route.fulfill({ json: { ...preview, preview: false } });
  });
  await click(page, '[data-fund-vdel="2"]');
  await expect(page.locator('#fvd-out')).toContainText('Не хватает мест');
  await expect(page.locator('[role=dialog] [data-save]')).toBeDisabled();
  preview.overbook_refused = null;
  await click(page, '#rf-preview');
  await expect(page.locator('[role=dialog] [data-save]')).toBeEnabled();
  await save(page);
  await notice(page, 'Версия удалена');
  await expect(page.locator('[data-fund-ver="2"]')).toHaveCount(0);
  expect(state.writes.map(req => new URL(req.url()).search)).toEqual([
    '?published=1&preview=1', '?published=1&preview=1', '?published=1',
  ]);
});

test('устаревший черновик блокирует обе кнопки публикации и обновляет экран', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '#fund-tools > summary');
  state.actions.set('POST /draft/publish?preview=1', route => {
    state.versions.pop();
    return route.fulfill({ status: 409, json: {
      detail: { code: 'stale_fund_draft', message: 'Черновик уже закрыт' },
    } });
  });
  await click(page, '#fund-preview');
  await expect(page.locator('#fp-out [role=alert]')).toHaveText('Черновик уже закрыт');
  await expect(page.locator('#fp-check')).toBeDisabled();
  await expect(page.locator('#fp-publish')).toBeDisabled();
  await expect(page.locator('#fund-new-draft')).toBeAttached();
  expect(state.writes).toHaveLength(1);
});

test('повторная проверка публикации сохраняет перевод брони и выбор поздних версий', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '#fund-tools > summary');
  const change = { entity: 'unit', id: 21, name: 'А21', field: 'label', valid_from: '2094-09-01' };
  const result = {
    version: { ...state.draft, status: 'published' }, transfers: [], fund_diff: state.diff,
    affected: { unassigned: [{ reservation_id: 71, text: 'Бронь 71 без объекта' }], category_missing: [] },
    propagated: [change], kept: [{ ...change, entity: 'category', name: 'C31', reason: 'своя правка' }],
    skipped: [{ ...change, entity: 'group', name: 'Корпус', reason: 'нет узла' }],
  };
  state.actions.set('POST /draft/publish?preview=1', route => {
    const { transfers, propagate } = route.request().postDataJSON();
    const affected = transfers.length ? { unassigned: [], category_missing: [] } : result.affected;
    return route.fulfill({ json: { preview: true, result: { ...result, affected, transfers,
      propagated: propagate ? result.propagated : [] }, diff: {} } });
  });
  state.actions.set('POST /draft/publish', route => {
    state.versions.pop();
    return route.fulfill({ json: { preview: false, result: { ...result, transfers: [{ reservation_id: 71 }] }, diff: {} } });
  });
  await click(page, '#fund-publish');
  const out = page.locator('#fp-out');
  await expect(out).toContainText('оставлено её значение (своя правка)');
  await expect(out).toContainText('не перенесено: нет узла');
  await expect(out).toContainText('объект А21 (label) — перенесено');
  const transfer = page.locator('[data-fp-transfer="71"]');
  await transfer.locator('..').click();
  await page.locator('#fp-cat-71').selectOption('32');
  await page.locator('#fp-propagate').locator('..').click();
  await expect(out).not.toContainText('объект А21 (label) — перенесено');
  await expect(transfer).toBeChecked();
  await expect(page.locator('#fp-cat-71')).toHaveValue('32');
  await click(page, '#fp-publish');
  await notice(page, 'переведено броней: 1');
  const body = { ...target, propagate: false, transfers: [{ reservation_id: 71, category_id: 32 }] };
  expect(state.writes.map(req => req.postDataJSON())).toEqual([
    { ...target, propagate: true, transfers: [] }, body, body,
  ]);
});

test('замена фонда требует новой проверки после отказа и скачивает предложенную копию', async ({ page }) => {
  const state = await openFund(page, false);
  const attempts = [];
  let previews = 0;
  state.actions.set('POST /reset?preview=1', route => route.fulfill({
    json: { ...resetPreview, fingerprint: 'check-' + ++previews },
  }));
  state.actions.set('POST /reset', route => {
    attempts.push(route.request());
    if (attempts.length === 1) return route.fulfill({ status: 503, json: { detail: 'Копия не создана' } });
    return route.fulfill({ json: { loaded: { units: 2 }, deleted: { units: 4 }, detached_tasks: 1,
      backup: 'test-backup.xlsx', backup_url: base + '/backups/test-backup.xlsx' } });
  });
  state.actions.set('GET /backups/test-backup.xlsx', route =>
    route.fulfill({ contentType: file('backup').mimeType, body: 'test backup' }));
  await selectReset(page);
  const go = page.locator('#fu-go');
  const word = page.locator('#fu-word');
  const check = async () => {
    await expect(go).toHaveText('Проверить');
    await go.click();
    await expect(page.locator('#fu-out')).toContainText('Проверьте состав фонда');
    await expect(page.locator('#fu-out')).toContainText('потеряют связь');
    await expect(go).toBeDisabled();
    await word.fill('ЗАМЕНИТЬ');
    await expect(go).toBeEnabled();
  };
  await check();
  await go.click();
  await expect(page.locator('#fu-out')).toContainText('Копия не создана');
  await check();
  const [download] = await Promise.all([page.waitForEvent('download'), go.click()]);
  expect(download.suggestedFilename()).toBe('test-backup.xlsx');
  await notice(page, 'Фонд заменён: объектов 2');
  expect(attempts).toHaveLength(2);
  for (const [index, req] of attempts.entries()) {
    const form = await new Response(req.postDataBuffer(), { headers: {
      'content-type': req.headers()['content-type'],
    } }).formData();
    expect(form.get('file').name).toBe('first.xlsx');
    expect(form.get('confirm')).toBe('ЗАМЕНИТЬ');
    expect(form.get('fingerprint')).toBe('check-' + (index + 1));
  }
});

test('дата черновика меняется из режима просмотра действующей версии', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '#fund-tools > summary');
  await page.locator('#fund-view').selectOption('current');
  await expect(page.locator('#fund-draft-open')).toBeVisible();
  await click(page, '#fund-draft-date');
  await page.locator('#fd-date').fill('2094-06-01');
  await retry(page, state, 'PATCH /draft', () => save(page),
    { ...target, valid_from: '2094-06-01' }, () => {
      state.draft.valid_from = '2094-06-01';
      return { rev: ++state.draft.rev, valid_from: state.draft.valid_from };
    }, 'Дата черновика изменена');
  await expect(page.locator('#fund-draft-bar')).toContainText('01.06.2094');
  await expect(page.locator('#fund-view')).toHaveValue('current');
});

test('узел создаётся внутри выбранного корпуса и отображается в разнице', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  await click(page, '[data-fund-node="11"]');
  await expect(page.locator('#fund-node-edit')).toBeVisible();
  await click(page, '#fund-node-add');
  await expect(page.locator('#fg-parent')).toHaveValue('11');
  await page.locator('#fg-title').fill('Крыло');
  const fields = { title: 'Крыло', parent_id: 11, sort_order: 100, escorted: false };
  await retry(page, state, 'POST /draft/groups', () => save(page), { ...target, ...fields }, () => {
    state.snapshot.groups.push({ id: 13, path: [11, 13], ...fields });
    state.diff.groups.push({ id: 13, kind: 'added', before: {}, after: fields });
    return { id: 13, rev: ++state.draft.rev };
  }, 'Узел сохранён');
  await expect(page.locator('[data-fund-node="13"]')).toContainText('Крыло');
  await expect(page.locator('#fund-draft-bar')).toContainText('Узел Крыло — новый');
});

test('перетаскивание узла в другой корпус не оставляет подсветку', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  state.actions.set('PUT /draft/groups/12', route => {
    Object.assign(state.snapshot.groups[1], { parent_id: 11, path: [11, 12], sort_order: 10 });
    return route.fulfill({ json: { id: 12, rev: ++state.draft.rev } });
  });
  const from = page.locator('[data-fund-node="12"]');
  const to = page.locator('[data-fund-node="11"]');
  await from.dragTo(to);
  await notice(page, 'Дерево изменено');
  expect(state.writes.map(r => r.postDataJSON())).toEqual([
    { ...target, title: 'Корпус 12', parent_id: 11, sort_order: 10 },
  ]);
  await expect(page.locator('.fund-tree .drop')).toHaveCount(0);
  await expect(from).toHaveCSS('padding-left', '22px');
});

test('ошибка режима эксплуатации не скрывает начальную загрузку', async ({ page }) => {
  const state = await openFund(page, false);
  const prod = page.locator('#fund-in-prod');
  await click(page, '#fund-tools > summary');
  await retry(page, state, 'PUT /in-production', async () => {
    await expect(prod).not.toBeChecked();
    await prod.locator('..').click();
    await confirm(page);
  }, { value: true }, () => {
    state.production = true;
    return { in_production: true };
  }, 'Шахматка в эксплуатации');
  await expect(prod).toBeChecked();
  await click(page, '[data-fund-tab=excel]');
  await page.getByText('Как заполнить четыре листа', { exact: true }).click();
  await expect(page.locator('#fu-guide')).toContainText('Площадь можно оставить пустой');
  await expect(page.locator('#fu-guide')).toContainText('Если убрать строку');
  await expect(page.locator('#fu-mode option')).toHaveCount(1);
  await expect(page.locator('#fu-mode')).toHaveValue('draft');
});

test('индивидуальный флаг меняет только выбранный объект', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  const cb = page.locator('[data-fund-flag="51"][data-unit="21"]');
  await retry(page, state, 'PUT /draft/flags', async () => {
    await expect(cb).not.toBeChecked();
    await cb.click();
  }, { ...target, unit_ids: [21], flag_id: 51, value: true }, () => {
    state.snapshot.units[0].flags = [51];
    state.diff.flags.push({ id: 21, kind: 'changed', before: { flags: [] }, after: { flags: [51] } });
    return { rev: ++state.draft.rev };
  });
  await expect(page.locator('#fund-draft-bar')).toContainText('Флаги объекта А21: +Балкон');
  await expect(page.locator('[data-fund-flag-all]')).not.toBeChecked();
  await click(page, '[data-fund-tab=units]');
  await expect(page.locator('[data-fund-unit="21"]')).toContainText('изменён');
  await expect(page.locator('[data-fund-unit="22"]')).not.toContainText('изменён');
});

test('при отказе публикации введённые параметры можно проверить повторно', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '#fund-tools > summary');
  const result = { affected: { unassigned: [], category_missing: [] }, propagated: [], kept: [],
    skipped: [], transfers: [], fund_diff: state.diff, version: state.draft };
  state.actions.set('POST /draft/publish?preview=1', route => route.fulfill({ json: { result, diff: {} } }));
  state.actions.set('POST /draft/publish', route =>
    route.fulfill({ status: 422, json: { detail: 'Нельзя опубликовать фонд' } }));
  await click(page, '#fund-publish');
  await expect(page.locator('#fp-out')).toContainText('Фонд не меняется');
  await click(page, '#fp-publish');
  await expect(page.locator('#fp-out [role=alert]')).toHaveText('Нельзя опубликовать фонд');
  await click(page, '#fp-check');
  await expect(page.locator('#fp-out')).toContainText('Фонд не меняется');
  expect(state.writes).toHaveLength(3);
});

test('уход с цели перетаскивания снимает подсветку без изменения дерева', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  const from = page.locator('[data-fund-node="12"]');
  const to = page.locator('[data-fund-node="11"]');
  await from.hover();
  await page.mouse.down();
  try {
    await to.hover();
    await to.hover();
    await expect(to).toHaveClass(/drop/);
    await page.locator('#fund-view').hover();
    await expect(to).not.toHaveClass(/drop/);
  } finally {
    await page.mouse.up();
  }
  expect(state.writes).toHaveLength(0);
});

test('неизвестный тип изменения не помечает действующий объект как новый или выведенный', async ({ page }) => {
  const state = await openFund(page);
  await click(page, '[data-fund-tab=flags]');
  // DiffEntryOut.kind — строка. Проверяем старый клиент при расширении ответа сервера.
  state.diff.units.push({ id: 21, kind: 'future_kind', before: { label: 'А21' }, after: { label: 'А21' } });
  await click(page, '[data-fund-node="11"]');
  await expect(page.locator('#fund-draft-bar')).toContainText('изменений: 1');
  await click(page, '[data-fund-tab=units]');
  const row = page.locator('[data-fund-unit="21"]');
  await expect(row.locator('.badge')).toHaveCount(0);
  await expect(row.locator('[data-fund-edit]')).toBeEnabled();
});

test('План отеля возвращает к черновику и к выбранной вкладке шахматки', async ({ page }) => {
  const { writes } = await openFund(page);
  await click(page, '#fund-tools > summary');
  const editor = page.getByRole('button', { name: 'Визуальный редактор' });
  const preview = page.getByRole('dialog', { name: 'План отеля' });
  await expect(editor).toBeVisible();
  await editor.click();
  await expect(preview.getByRole('heading', { name: 'Будет позже' })).toBeVisible();
  await preview.getByRole('button', { name: 'Вернуться назад' }).click();
  await expect(editor).toBeFocused();
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  expect(writes).toHaveLength(0);

  await page.evaluate(() => window.navigate('stays'));
  const plan = page.getByRole('button', { name: 'План отеля', exact: true });
  await expect(plan).toBeVisible();
  const active = page.locator('#view-stays [data-stab][aria-pressed=true]');
  const title = await active.innerText();
  await plan.click();
  await expect(preview.getByRole('heading', { name: 'Будет позже' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(plan).toBeFocused();
  await expect(active).toHaveText(title);
});

test('импорт Excel отклоняет устаревшую проверку и открывает появившийся черновик', async ({ page }) => {
  const { actions, writes, versions, draft } = await openFund(page, false);
  const pending = Promise.withResolvers();
  const zero = { added: 0, changed: 0, retired: 0 };
  actions.set('POST /import/preview', async route => {
    await pending.promise;
    await route.fulfill({ json: { preview_token: 'verified-snapshot', counts: {
      units: { ...zero, added: 3 }, groups: zero, categories: zero, flags: { created: 1, renamed: 0, recoloured: 0 },
    } } });
  });
  actions.set('POST /import', route => {
    versions.push(draft);
    return route.fulfill({ status: 409, json: { detail: 'Черновик уже существует' } });
  });
  await click(page, '[data-fund-tab=excel]');
  await expect(page.getByRole('heading', { name: '1. Подготовьте файл' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '2. Проверьте данные' })).toBeVisible();
  await page.getByText('Пример', { exact: true }).click();
  await expect(page.locator('#fu-sample')).toContainText('Корпус А');
  const template = page.getByRole('button', { name: 'Шаблон с текущим фондом' });
  await page.route('**/api/stays/fund/export?date=*', r => r.fulfill({ body: 'example' }));
  const [download] = await Promise.all([page.waitForEvent('download'), template.click()]);
  expect(download.suggestedFilename()).toMatch(/^fund-.*\.xlsx$/);
  const go = page.locator('#fu-go');
  await page.locator('#fu-file').setInputFiles(file('first.xlsx'));
  await go.click();
  await expect.poll(() => writes.length).toBe(1);
  await page.locator('#fu-date').fill('2093-01-01');
  pending.resolve();
  await expect(page.locator('#loading')).toBeHidden();
  await expect(go).toHaveText('Проверить');
  for (const change of [
    () => click(page, '#fu-cancel'),
    () => page.locator('#fu-file').setInputFiles(file('second.xlsx')),
    () => page.locator('#fu-mode').selectOption('reset'),
    () => page.locator('#fu-mode').selectOption('draft'),
  ]) {
    if (await page.locator('#fu-mode').inputValue() === 'draft') {
      await go.click();
      await expect(go).toHaveText('Применить файл');
      await expect(page.locator('#fu-out')).toContainText('Проверка пройдена');
    }
    await change();
    await expect(page.locator('#fu-out')).toBeEmpty();
    await expect(go).toHaveText('Проверить');
  }
  await go.click();
  await expect(go).toHaveText('Применить файл');
  await go.click();
  await expect(page.locator('#fu-out')).toContainText('Черновик уже существует');
  expect(writes.at(-1).postDataBuffer().toString()).toContain('verified-snapshot');
  await page.getByRole('button', { name: 'Открыть черновик', exact: true }).last().click();
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  expect(writes.filter(r => r.url().endsWith('/import'))).toHaveLength(1);
});

test('запоздалая ошибка проверки Excel не заменяет результат нового файла', async ({ page }) => {
  const { actions, writes } = await openFund(page, false);
  const pending = Promise.withResolvers();
  actions.set('POST /import/preview', async route => {
    if (writes.length === 1) await pending.promise;
    await route.fulfill({ status: 422, json: { errors: [
      { sheet: 'Объекты', row: 2, message: 'Нет категории' },
    ] } });
  });
  await click(page, '[data-fund-tab=excel]');
  await page.locator('#fu-file').setInputFiles(file('first.xlsx'));
  await click(page, '#fu-go');
  await expect.poll(() => writes.length).toBe(1);
  await page.locator('#fu-file').setInputFiles(file('second.xlsx'));
  pending.resolve();
  await expect(page.locator('#loading')).toBeHidden();
  await expect(page.locator('#fu-out')).toBeEmpty();
  await click(page, '#fu-go');
  await expect(page.locator('#fu-out')).toContainText('Объекты, строка 2: Нет категории');
});

test('опубликованный номер открывает карточку со всеми особенностями без редактирования', async ({ page }) => {
  const { snapshot, writes } = await openFund(page);
  snapshot.categories[0].weight = 1.5;
  snapshot.groups[0].escorted = true;
  snapshot.flag_groups = [{ id: 61, title: 'Вид', symbol: '◇', color: '#654321', show: false }];
  snapshot.flags.push({ id: 52, title: 'Море', group_id: 61 });
  Object.assign(snapshot.units[0], { area: 42.5, bedrooms: 1, capacity: 3, linked_unit_id: 22, flags: [51, 52] });
  Object.assign(snapshot.units[1], { group_id: null, path: [], floor: '' });
  await page.locator('#fund-view').selectOption('current');
  await expect(page.locator('#fund-draft-open')).toBeAttached();
  await click(page, '[data-fund-tab=units]');
  const row = page.locator('[data-fund-unit="21"]');
  await expect(row).not.toContainText('Море');
  await row.getByRole('button', { name: 'А21' }).click();
  const dialog = page.getByRole('dialog');
  for (const text of ['Номер А21', 'Корпус 11 · Этаж 2', 'Категория 31', 'Балкон', '◇ Море',
    'Батлер · Да · Вес 1.5', 'Площадь 42.5 м² · Спален 1 · Гостей 3', 'Соединён с А22']) {
    await expect(dialog).toContainText(text);
  }
  await expect(dialog.locator('input, select, textarea, [data-save]')).toHaveCount(0);
  await dialog.locator('button[data-close]').filter({ hasText: 'Закрыть' }).click();
  await page.locator('[data-fund-unit="22"]').getByRole('button', { name: 'А22' }).click();
  await expect(dialog).toContainText('Весь отель · Без этажа');
  await expect(dialog).toContainText('Батлер · Нет');
  await expect(dialog).toContainText('Площадь — м² · Спален — · Гостей —');
  await expect(dialog).not.toContainText('Соединён с');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  expect(writes).toHaveLength(0);
});
