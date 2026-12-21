import { expect, test } from './fixtures.mjs';
import { click, fail, prepare, toast } from './visits.mjs';

const base = '**/api/stays/fund';
const tab = (page, name) => click(page, '[data-fund-tab=' + name + ']');
const openTools = page => click(page, '#fund-tools > summary');
async function openTree(page) {
  await tab(page, 'flags');
  await expect(page.locator('.fund-tree')).toBeVisible();
}
const close = page => click(page, '#modal [data-close]');
const empty = { categories: [], groups: [], flags: [], units: [], kinds: [] };
const past = { id: 11, status: 'published', valid_from: '2000-01-01', rev: 1 };
const active = { ...past, id: 12, valid_from: '2020-12-01' };
const draft = { ...active, id: 13, status: 'draft', valid_from: '2097-01-01' };
const group = { id: 2, path: [2], title: 'Лес', parent_id: null, sort_order: 1 };
const category = { id: 31, title: 'Стандарт', code: 'СТ', kind_id: 1, weight: 1, sort_order: 1 };
const snapshot = {
  groups: [group, { ...group, id: 3, title: 'Озеро', path: [3], sort_order: 2 }],
  categories: [category], kinds: [{ id: 1, title: 'Домик', archived: true, sort_order: 1 }],
  flags: [{ id: 71, title: 'Сад', archived: true, color: '#ffffff', sort_order: 1 }],
  units: [21, 22].map(id => ({ id, label: 'Дом ' + id, floor: '', category_id: 31, group_id: null, path: [], flags: id === 21 ? [71] : [] })),
};

async function setup(page, snap = snapshot, diff = empty, versions = [past, active, draft]) {
  await prepare(page);
  await page.route(base, r => r.fulfill({ json: { in_production: false } }));
  await page.route(base + '/versions', r => r.fulfill({ json: versions }));
  await page.route(base + '/draft/diff', r => r.fulfill({ json: diff }));
  await page.route(base + '/snapshot?*', r => {
    const id = Number(new URL(r.request().url()).searchParams.get('version_id'));
    const version = versions.find(v => v.id === id) || active;
    return r.fulfill({ json: { ...(version === past ? empty : snap), version } });
  });
  await page.goto('/#/settings/stays_fund');
  await expect(page.locator('#fund-view')).toHaveValue(versions.includes(draft) ? 'draft' : 'current');
}

test('пустые справочники и черновик объясняют, с чего начать настройку фонда', async ({ page }) => {
  await setup(page, empty);
  const body = page.locator('#fund-tab-body');
  await tab(page, 'flags');
  await expect(body).toContainText('Флагов нет');
  await tab(page, 'directories');
  await expect(body.getByRole('heading', { name: 'Типы размещения' })).toBeVisible();
  await expect(body.locator('[data-fund-kind], [data-fund-cat]')).toHaveCount(0);
  await expect(body).toContainText('Сначала добавьте тип размещения выше.');
  await expect(body.locator('#fund-cat-add')).toBeDisabled();
  await openTools(page);
  await click(page, '#fund-flags-dict');
  await expect(page.locator('#modal')).toContainText('Флагов пока нет');
});

test('архивная версия сбрасывает выбранный узел, выгружается с датой начала и доступна для чтения', async ({ page }) => {
  await setup(page);
  await openTree(page);
  await click(page, '[data-fund-node="2"]');
  await expect(page.locator('#fund-node-edit')).toBeVisible();
  await openTools(page);
  await expect(page.locator('[data-fund-ver="11"] .badge')).toHaveClass(/muted/);
  await click(page, '[data-fund-open="11"]');
  await expect(page.locator('#fund-view')).toHaveValue('v:11');
  await expect(page.locator('[data-fund-node=""]')).toHaveClass(/active/);
  await tab(page, 'units');
  await expect(page.locator('#fund-tab-body td.empty')).toHaveAttribute('colspan', '7');
  const url = base + '/export?date=' + past.valid_from;
  await page.route(url, r => r.fulfill({ body: 'file' }));
  const [download] = await Promise.all([page.waitForEvent('download'), click(page, '#fund-export')]);
  expect(download.suggestedFilename()).toBe('fund-' + past.valid_from + '.xlsx');
  await click(page, '#fund-draft-open');
  await expect(page.locator('[data-fund-unit]')).toHaveCount(2);
});

test('архивные флаг и вид доступны в прежних назначениях, но скрыты для новых', async ({ page }) => {
  await setup(page, { ...snapshot, kinds: [...snapshot.kinds, { id: 2, title: 'Номер', archived: false, sort_order: 2 }] });
  await tab(page, 'units');
  await click(page, '[data-fund-pick="21"]');
  await expect(page.locator('#fund-merge')).toContainText('(1)');
  await click(page, '[data-fund-pick="21"]');
  await expect(page.locator('#fund-merge')).toContainText('(0)');
  await click(page, '[data-fund-edit="21"]');
  await expect(page.locator('[data-fu-flag="71"]')).toBeChecked();
  await expect(page.locator('#fu-group')).toHaveValue('');
  await close(page);
  await click(page, '#fund-unit-add');
  await expect(page.locator('[data-fu-flag]')).toHaveCount(0);
  await close(page);
  await tab(page, 'directories');
  await click(page, '[data-fund-cat-edit="31"]');
  await expect(page.locator('#fc-kind option:checked')).toHaveText('Домик (архив)');
  await close(page);
  await click(page, '#fund-cat-add');
  await expect(page.locator('#fc-kind')).toContainText('Номер');
  await expect(page.locator('#fc-kind')).not.toContainText('Домик');
});

test('в пустом узле нет объектов для назначения флагов', async ({ page }) => {
  await setup(page, { ...snapshot, flags: [{ ...snapshot.flags[0], archived: false }] });
  await openTree(page);
  await click(page, '[data-fund-node="3"]');
  await expect(page.locator('#fund-node-edit')).toBeVisible();
  const body = page.locator('#fund-tab-body');
  await expect(body.locator('[data-fund-flag-all="71"]')).toBeVisible();
  await expect(body.locator('td.empty')).toHaveText('Объектов в узле нет');
  await expect(body.locator('td.empty')).toHaveAttribute('colspan', '2');
});

test('импорт объясняет запрет второго черновика', async ({ page }) => {
  await setup(page);
  await click(page, '[data-fund-tab=excel]');
  await expect(page.locator('#fu-draft')).toContainText('черновик один');
  await expect(page.locator('#fu-go')).toBeDisabled();
  await page.locator('#fu-mode').selectOption('reset');
  await expect(page.locator('#fu-reset')).toBeVisible();
  await page.locator('#fu-mode').selectOption('draft');
  await expect(page.locator('#fu-go')).toBeDisabled();
  await page.locator('#fu-draft button').click();
  await expect(page.locator('[data-fund-tab=units]')).toHaveAttribute('aria-current', 'page');
});

test('импорт показывает ошибки целого файла и текстового ответа прокси, затем число выводимых объектов', async ({ page }) => {
  const versions = [past, active];
  await setup(page, snapshot, empty, versions);
  await click(page, '[data-fund-tab=excel]');
  await click(page, '#fu-go');
  await toast(page, 'Выберите файл');
  await page.locator('#fu-file').setInputFiles({ name: 'rooms.xlsx', mimeType: 'application/octet-stream', buffer: Buffer.from('test') });
  const url = base + '/import';
  await page.route(url, r => {
    versions.push(draft);
    return r.fulfill({ json: { valid_from: draft.valid_from, diff: empty, retired: [21] } });
  });
  const zero = { added: 0, changed: 0, retired: 0 };
  await page.route(url + '/preview', r => r.fulfill({ json: { counts: {
    units: { ...zero, retired: 1 }, categories: zero, groups: zero, flags: { created: 0, renamed: 0, recoloured: 0 },
  } } }));
  await page.route(url + '/preview', r => r.fulfill({ status: 422, json: { errors: [{ message: 'Неверный формат' }] } }), { times: 1 });
  await page.route(url + '/preview', r => r.fulfill({ status: 502, body: 'Bad gateway' }), { times: 1 });
  for (const msg of ['Ошибка 502', 'файл: Неверный формат', 'Проверка пройдена', 'будут выведены: 1']) {
    await click(page, '#fu-go');
    await expect(page.locator(msg.includes('выведены') ? '#toast-host' : '#fu-out')).toContainText(msg);
  }
  await expect(page.locator('#fund-view')).toHaveValue('draft');
});

test('объекты без узла с общей категорией объединяются без предупреждения', async ({ page }) => {
  await setup(page);
  await tab(page, 'units');
  await click(page, '[data-fund-pick="21"]');
  await expect(page.locator('#fund-merge')).toContainText('(1)');
  await click(page, '[data-fund-pick="22"]');
  await click(page, '#fund-merge');
  await expect(page.locator('#fm-group')).toHaveValue('');
  await expect(page.locator('#modal .dict-banner')).toHaveCount(0);
  await close(page);
  await click(page, '[data-fund-split="21"]');
  await expect(page.locator('#modal')).toContainText('Разделить');
});

test('при смене версии показаны выведенные узел и категория, для прежних ссылок виден номер', async ({ page }) => {
  const retired = (id, before) => ({ id, kind: 'retired', before, after: {} });
  const diff = {
    categories: [retired(32, { ...category, id: 32, code: 'МН' }),
      { kind: 'changed', id: 31, before: { kind_id: 77, alias: 'Л' }, after: { kind_id: 1, alias: 'С' } }],
    groups: [retired(4, { title: 'Река' }), { kind: 'changed', id: 2, before: { parent_id: 4 }, after: { parent_id: null } }],
    units: [retired(23, { label: 'Дом 23', category_id: 32, group_id: 4, floor: '' }),
      { kind: 'changed', id: 21, before: { category_id: 32, label: 'Дом 21' }, after: { category_id: 31, label: 'Дом 21' } }],
    flags: [{ id: 23, before: { flags: [72] }, after: { flags: [] } }],
  };
  await setup(page, snapshot, diff);
  await tab(page, 'units');
  await openTools(page);
  await click(page, '#fund-draft-bar summary');
  const bar = page.locator('#fund-draft-bar');
  await expect(bar).toContainText('Категория МН — выведена');
  await expect(bar).toContainText('Узел Река — выведен');
  await expect(bar).toContainText('родитель: #4 → без узла');
  await expect(bar).toContainText('категория: #32 → СТ');
  await expect(bar).toContainText('вид: #77 → Домик');
  await expect(bar).toContainText('alias: Л → С');
  await expect(bar).toContainText('Флаги объекта #23: −#72');
  await expect(page.locator('[data-fund-unit="23"]')).toContainText('Дом 23');
  await expect(page.locator('[data-fund-unit="23"] td').nth(2)).toHaveText('—');
});

test('публикация последней версии без переводов не предлагает применять изменения к поздним датам', async ({ page }) => {
  const versions = [past, active, draft];
  await setup(page, snapshot, empty, versions);
  await openTools(page);
  const warning = { reservation_id: 123, text: 'Бронь 123' };
  const result = { version: { ...draft, status: 'published' }, fund_diff: empty, transfers: [],
    affected: { unassigned: [warning], category_missing: [warning] }, propagated: [], kept: [], skipped: [] };
  const url = base + '/draft/publish';
  await page.route(url + '?preview=1', r => r.fulfill({ json: { preview: true, result, diff: {} } }));
  await page.route(url, r => {
    versions.pop();
    versions.push(result.version);
    return r.fulfill({ json: { preview: false, result, diff: {} } });
  });
  await click(page, '#fund-publish');
  await expect(page.locator('[data-fp-transfer="123"]')).toHaveCount(1);
  await expect(page.locator('#fp-propagate')).toHaveCount(0);
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#fp-publish')]);
  expect(req.postDataJSON()).toMatchObject({ propagate: true, transfers: [] });
  await toast(page, 'Фонд опубликован с');
  await expect(page.locator('#fund-view')).toHaveValue('v:' + draft.id);
  await expect(page.locator('#toast-host')).not.toContainText('переведено броней');
});

test('перетаскивание узла на себя и в своё место не пишет изменения, перенос в конец меняет порядок', async ({ page }) => {
  await setup(page);
  await openTree(page);
  const record = [];
  await page.route(base + '/draft/groups/*', r => {
    record.push(r.request().postDataJSON());
    return r.fulfill({ json: { rev: draft.rev + record.length } });
  });
  const node = page.locator('[data-fund-node="2"]');
  for (const target of [node, page.locator('[data-fund-before="2"]'), page.locator('[data-fund-before=""]')]) {
    const reload = page.waitForResponse(base + '/versions');
    await node.dragTo(target);
    await reload;
    await expect(page.locator('#loading')).toBeHidden();
  }
  expect(record.map(x => [x.title, x.parent_id, x.sort_order])).toEqual([['Лес', null, 20], ['Озеро', null, 10]]);
});

test('устаревшая ревизия при переносе узла обновляет фонд один раз', async ({ page }) => {
  const versions = [past, active, draft];
  await setup(page, snapshot, empty, versions);
  await openTree(page);
  const requests = [];
  await page.route(base + '/versions', r => { requests.push('reload'); return r.fulfill({ json: versions }); });
  await page.route(base + '/draft/groups/2', r => {
    requests.push('write');
    versions.pop();
    return fail(r, { code: 'stale_fund_draft', message: 'Уже опубликовано' }, 409);
  });
  await page.locator('[data-fund-node="2"]').dragTo(page.locator('[data-fund-node="3"]'));
  await toast(page, 'Уже опубликовано');
  await expect(page.locator('#fund-view')).toHaveValue('current');
  expect(requests).toEqual(['write', 'reload']);
});

test('запоздалая запись объекта не закрывает новую форму и не переносит в неё конфликт', async ({ page }) => {
  await setup(page);
  await tab(page, 'units');
  for (const error of [false, true]) {
    const gate = Promise.withResolvers();
    const url = base + '/draft/units/21';
    await page.route(url, async r => {
      await gate.promise;
      return error ? fail(r, { message: 'Ревизия изменилась', code: 'stale_fund_draft' }, 409) : r.fulfill({ json: { rev: 2 } });
    }, { times: 1 });
    await click(page, '[data-fund-edit="21"]');
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
    try {
      await page.keyboard.press('Escape');
      await page.locator('#fund-unit-add').press('Enter');
      await page.locator('#fu-label').fill('Новый номер');
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await expect(page.locator('#toast-host')).toContainText(error ? 'Ревизия изменилась' : 'Объект сохранён');
    await expect(page.locator('#fu-label')).toHaveValue('Новый номер');
    await expect(page.locator('#modal [data-fund-conflict]')).toBeHidden();
    await close(page);
  }
});

test('первый отказ переноса не помечает ни один объект перенесённым, повтор отправляет всю выборку', async ({ page }) => {
  await setup(page);
  await tab(page, 'units');
  await click(page, '[data-fund-pick="21"]');
  await expect(page.locator('#fund-merge')).toContainText('(1)');
  await click(page, '[data-fund-pick="22"]');
  await expect(page.locator('#fund-merge')).toContainText('(2)');
  await click(page, '#fund-move');
  await page.locator('#fu-group').selectOption('2');
  const attempts = [];
  await page.route(base + '/draft/units/*', r => {
    attempts.push([new URL(r.request().url()).pathname.split('/').at(-1), r.request().postDataJSON().rev]);
    return attempts.length === 1 ? fail(r, 'Нет свободного узла') : r.fulfill({ json: { rev: attempts.length } });
  });
  await click(page, '#modal [data-save]');
  await toast(page, 'Нет свободного узла');
  await expect(page.locator('#toast-host')).not.toContainText('Перенесено в выбранный узел');
  await click(page, '#modal [data-save]');
  await toast(page, 'Узел изменён');
  expect(attempts).toEqual([['21', draft.rev], ['21', draft.rev], ['22', 2]]);
});

test('поле с собственной правкой будущей версии не показывает пустую причину', async ({ page }) => {
  const later = { ...active, id: 15, valid_from: '2097-12-01' };
  await setup(page, snapshot, empty, [past, active, draft, later]);
  await openTools(page);
  const change = { entity: 'unit', id: 21, field: 'floor', name: 'Дом 21', value: '3', valid_from: later.valid_from };
  const result = {
    version: { ...draft, status: 'published' }, fund_diff: empty, transfers: [], propagated: [], kept: [change], skipped: [{ entity: 'zone', id: 34, reason: 'нет в версии', valid_from: later.valid_from }],
    affected: { unassigned: [], category_missing: [] },
  };
  await page.route(base + '/draft/publish?preview=1', r => r.fulfill({ json: { preview: true, result, diff: {} } }));
  await click(page, '#fund-preview');
  await expect(page.locator('#fp-out li')).toContainText(['zone #34 — не перенесено: нет в версии']);
  await expect(page.locator('#fp-out li').filter({ hasText: 'Дом 21' })).toHaveText(/объект Дом 21 \(floor\) — оставлено её значение$/);
});

test('возврат мыши к исходному узлу без переноса не меняет дерево', async ({ page }) => {
  await setup(page);
  await openTree(page);
  const writes = [];
  await page.route(base + '/draft/groups/*', r => { writes.push(r.request().method()); return fail(r, 'Лишняя запись'); });
  const source = page.locator('[data-fund-node="2"]');
  const target = page.locator('[data-fund-node="3"]');
  await source.hover();
  const rendered = page.waitForResponse(base + '/versions');
  await page.mouse.down();
  try {
    await target.hover();
    await source.hover();
  } finally { await page.mouse.up(); }
  await rendered;
  await expect(source).toBeVisible();
  expect(writes).toEqual([]);
});

test('ответ на вывод узла не сбрасывает выбор соседнего узла', async ({ page }) => {
  await setup(page);
  await openTree(page);
  await click(page, '[data-fund-node="2"]');
  await click(page, '#fund-node-retire');
  const gate = Promise.withResolvers();
  const url = base + '/draft/groups/2?*';
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { ok: true } }); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-yes]')]);
  const other = page.locator('[data-fund-node="3"]');
  try {
    await other.press('Enter');
    await expect(other).toHaveClass(/active/);
    await page.route(base + '/snapshot?*', r => r.fulfill({ json: { ...snapshot, groups: snapshot.groups.slice(1), version: draft } }));
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await toast(page, 'Узел выведен');
  await expect(page.locator('[data-fund-node="2"]')).toHaveCount(0);
  await expect(other).toHaveClass(/active/);
});

test('при перетаскивании текста на узел не предлагается перенос поддерева', async ({ page }) => {
  await setup(page);
  await openTree(page);
  const target = page.locator('[data-fund-node="2"]');
  await expect(target.drop({ data: { 'text/plain': '3' } })).rejects.toThrow(/did not accept the drop/);
  await expect(target).not.toHaveClass(/drop/);
});

test('при отказе переноса узла перечитывается дерево и сохраняется текущий черновик', async ({ page }) => {
  await setup(page);
  await openTree(page);
  await page.route(base + '/draft/groups/2', r => fail(r, 'Перенос узла недоступен'));
  const reload = page.waitForResponse(base + '/versions');
  await page.locator('[data-fund-node="2"]').dragTo(page.locator('[data-fund-node="3"]'));
  await reload;
  await toast(page, 'Перенос узла недоступен');
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  await expect(page.locator('[data-fund-node="2"]')).toHaveCSS('padding-left', '8px');
});

test('устаревший ответ не запускает обновление фонда после ухода в другой раздел настроек', async ({ page }) => {
  await setup(page);
  await openTree(page);
  const gate = Promise.withResolvers();
  const url = base + '/draft/groups/2';
  let reloads = 0;
  await page.route(base + '/versions', r => { reloads++; return r.fulfill({ json: [past, active] }); });
  await page.route(url, async r => {
    await gate.promise;
    await fail(r, { code: 'stale_fund_draft', message: 'Версия уже опубликована' }, 409);
  });
  const source = page.locator('[data-fund-node="2"]');
  const [req] = await Promise.all([page.waitForRequest(url), source.dragTo(page.locator('[data-fund-node="3"]'))]);
  try {
    await page.getByRole('button', { name: '← Настройки', exact: true }).press('Enter');
    await expect(page.locator('#fund-view')).toHaveCount(0);
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await toast(page, 'Версия уже опубликована');
  await expect(page.locator('[data-st=overview]')).toHaveAttribute('aria-current', 'page');
  expect(reloads).toBe(0);
});

test('при снятии отметки объединение проверяет актуальный выбор до обновления кнопки', async ({ page }) => {
  await setup(page);
  await tab(page, 'units');
  const merge = page.locator('#fund-merge');
  await click(page, '[data-fund-pick="21"]');
  await expect(merge).toContainText('(1)');
  await click(page, '[data-fund-pick="22"]');
  await expect(merge).toBeEnabled();
  const gate = Promise.withResolvers();
  const url = base + '/versions';
  await page.route(url, async r => {
    await gate.promise;
    await r.fulfill({ json: [past, active, draft] });
  });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-fund-pick="22"]')]);
  try {
    await merge.press('Enter');
    await toast(page, 'Отметьте хотя бы два объекта');
    await expect(page.locator('#fm-group')).toHaveCount(0);
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(merge).toBeDisabled();
  await expect(merge).toContainText('(1)');
});

test('черновик без сравнения и с неполным справочником открывается для проверки', async ({ page }) => {
  const unit = { ...snapshot.units[0], group_id: 2, path: [99, 2], flags: [72], label: '' };
  await setup(page, { ...snapshot, groups: [{ ...group, path: unit.path }], units: [unit] }, null);
  await tab(page, 'units');
  await expect(page.locator('#fund-draft-bar')).toContainText('изменений: 0');
  const row = page.locator('[data-fund-unit="21"]');
  await expect(row.locator('[title="Лес"]')).toHaveText('Лес');
  await expect(row.locator('td').nth(5)).toBeEmpty();
  await click(page, '[data-fund-retire="21"]');
  await expect(page.locator('#modal')).toContainText('Вывести объект');
  await page.keyboard.press('Escape');
  await expect(row).toBeVisible();
});

test('события переноса без узла-источника не записывают дерево в черновике и опубликованной версии', async ({ page }) => {
  await setup(page);
  await openTree(page);
  let requests = 0;
  await page.route(base + '/draft/groups/**', r => { requests++; return fail(r, 'Перенос не ожидался'); });
  const source = page.locator('[data-fund-node=""]');
  const target = page.locator('[data-fund-node="2"]');
  for (const version of ['draft', 'current']) {
    if (version === 'current') {
      await page.locator('#fund-view').selectOption('current');
      await expect(page.locator('#fund-node-add')).toHaveCount(0);
      await expect(target).not.toHaveAttribute('draggable', 'true');
    }
    const transfer = await page.evaluateHandle(() => new DataTransfer());
    await source.dispatchEvent('dragstart', { dataTransfer: transfer });
    await target.dispatchEvent('drop', { dataTransfer: transfer });
    await transfer.dispose();
    await expect(target).not.toHaveClass(/drop/);
    await expect(page.locator('#toast-host')).not.toContainText('Дерево изменено');
  }
  expect(requests).toBe(0);
});
