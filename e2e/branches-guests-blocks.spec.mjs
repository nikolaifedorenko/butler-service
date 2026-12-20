import { expect, test } from './fixtures.mjs';
import { click, open, prepare, tab, toast } from './visits.mjs';

const path = '**/api/stays/blocks';
const block = { id: 708, version: 2, title: 'Конференция', start: '2026-12-03', end: '2026-12-06',
  grid: { 991: { '2026-12-03': 2 } }, placed: 2, missing: 0, short: [] };
const list = { ...block, short: false, top: [{ code: 'Люкс', max: 2 }], nights: 3 };
const modal = page => page.locator('#modal');
const card = page => page.evaluate(async () => (await import('/static/js/modules/stays_blocks.js')).openBlockCard(708));
test.beforeEach(async ({ page }) => {
  await prepare(page);
  await page.route(path + '/708', r => r.fulfill({ json: r.request().method() === 'GET' ? block : { result: { id: block.id } } }));
});

test('поздняя проверка удаления не меняет другую карточку блока', async ({ page }) => {
  const gate = Promise.withResolvers();
  const url = path + '/708?*';
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { diff: {} } }); });
  await card(page);
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#bg-delete')]);
  try {
    await page.keyboard.press('Escape');
    await expect(modal(page)).toBeHidden();
    await card(page);
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(modal(page).locator('[data-save]')).toHaveText('Сохранить');
  await expect(page.locator('#rf-preview-out')).toBeEmpty();
});

test('пустое количество не очищает остатки без явного нуля', async ({ page }) => {
  await card(page);
  const cell = page.locator('[data-bg-c="991"]').first();
  await cell.click();
  await page.locator('#bg-qty').clear();
  await click(page, '#bg-set');
  await toast(page, 'Остаток — целое число');
  await expect(cell).toContainText('2');
  await page.locator('#bg-qty').fill('0');
  await click(page, '#bg-set');
  await expect(cell).toHaveClass(/dirty/);
});

test('выделение прямоугольника мышью и Shift, проверка границ количества и ночей', async ({ page }) => {
  await card(page);
  await click(page, '#bg-set');
  await toast(page, 'Выделите клетки сетки');
  await page.locator('#bg-wrap th').first().click();
  const first = page.locator('[data-r="0"][data-i="0"]');
  const last = page.locator('[data-r="1"][data-i="1"]');
  await first.hover();
  await page.mouse.down();
  try { await last.hover(); } finally { await page.mouse.up(); }
  await expect(page.locator('#bg-sel-info')).toContainText('клеток: 4');
  await first.click();
  await last.click({ modifiers: ['Shift'] });
  await expect(page.locator('.bg-table td.sel')).toHaveCount(4);
  await click(page, '#bg-clear');
  await page.locator('#bg-qty').fill('501');
  await click(page, '#bg-set');
  await toast(page, 'Остаток — целое число');
  await page.locator('#bg-fill-qty').fill('-1');
  await click(page, '#bg-fill');
  await page.locator('#bg-fill-qty').fill('2');
  await page.locator('#bg-fill-from').clear();
  await click(page, '#bg-fill');
  await toast(page, 'Укажите ночи');
});

test('усечение периода не передаёт пустую категорию из архива и показывает потерю ночей', async ({ page }) => {
  await card(page);
  await expect(page.locator('.bg-table')).toContainText('#991');
  await page.locator('#bg-start').clear();
  await page.locator('#bg-end').clear();
  await page.locator('#bg-start').fill('2026-12-04');
  await expect(page.locator('#bg-note')).toContainText('Ночей вне дат блока: 1');
  const url = path + '/708?preview=1';
  await page.route(url, r => r.fulfill({ json: { diff: {}, result: { dropped: ['2026-12-03'] } } }));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#rf-preview')]);
  expect(req.postDataJSON().grid).toEqual({});
  await expect(page.locator('#rf-preview-out')).toContainText('Уйдут ночи вне новых дат: 1');
  await page.route(path + '/708?version=*', r => r.fulfill({ json: { diff: {}, overbook_refused: 'Нет свободных объектов' } }));
  await click(page, '#bg-delete');
  await expect(page.locator('#rf-preview-out')).toContainText('Нет свободных объектов');
  await expect(modal(page).locator('[data-save]')).not.toHaveText('Удалить');
  await click(page, '#modal [data-save]');
  await expect(page.locator('#bg-start')).toHaveValue('2026-12-03');
});

test('поиск блоков, пустой справочник категорий и смена границ периода', async ({ page }) => {
  await page.route('**/api/stays/fund/snapshot?*', async r => {
    const snap = await (await r.fetch()).json();
    await r.fulfill({ json: { ...snap, categories: [], units: [] } });
  });
  const url = path + '?*';
  await page.route(url, r => r.fulfill({ json: { rows: [list], total: 2 } }));
  await open(page);
  await tab(page, 'blocks');
  const row = page.locator('[data-bl-row="708"]');
  await row.press('ArrowLeft');
  const summary = page.locator('[data-pk-dd=cat] summary');
  await summary.click();
  await expect(page.locator('[data-pk-dd=cat] .sf-list')).toHaveText('нет');
  await summary.click();
  const change = fn => Promise.all([page.waitForResponse(url), fn()]);
  const period = mode => change(() => page.locator('#pd-mode').selectOption(mode));
  await period('custom');
  await page.locator('#pd-first').clear();
  await page.locator('#pd-last').clear();
  await change(() => page.locator('#pd-first').fill('2026-01-01'));
  await change(() => page.locator('#pd-last').fill('2026-01-04'));
  await period('month');
  await period('custom');
  await expect(page.locator('#pd-last')).toHaveValue('2026-01-04');
  for (const dir of ['desc', 'asc']) {
    const [res] = await change(() => click(page, '[data-bl-sort=start]'));
    expect(new URL(res.url()).searchParams.get('dir')).toBe(dir);
  }
  const [res] = await change(() => page.locator('#bl-q').fill('Конференция'));
  expect(new URL(res.url()).searchParams.get('q')).toBe('Конференция');
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { rows: [list], total: 20 } }); }, { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#bl-more')]);
  try { await change(() => click(page, '#bl-short')); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#bl-total')).not.toContainText('20');
});

test('запоздалое удаление не закрывает другую карточку блока', async ({ page }) => {
  await card(page);
  const url = path + '/708?*';
  await page.route(url, r => r.fulfill({ json: { diff: {} } }));
  await click(page, '#bg-delete');
  await expect(modal(page).locator('[data-save]')).toHaveText('Удалить');
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { ok: true } }); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  try {
    await page.keyboard.press('Escape');
    await expect(modal(page)).toBeHidden();
    await card(page);
    await page.locator('#bg-title').fill('Другая конференция');
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator('#bg-title')).toHaveValue('Другая конференция');
});

test('после обновления блока без дат не остаются ночи, а нехватка показывается по номеру категории', async ({ page }) => {
  await card(page);
  const short = [{ category_id: 992, first: block.start, last: block.start, missing: 1 }];
  await page.route(path + '/708', r => r.fulfill({ json: r.request().method() === 'GET'
    ? { ...block, start: null, end: null, short } : { result: { id: block.id } } }));
  await click(page, '#modal [data-save]');
  await expect(page.locator('[data-block-short]')).toContainText('#992: не хватает 1');
  await expect(page.locator('[data-bg-c]')).toHaveCount(0);
});

test('при изменении дат с нажатой кнопкой мыши выделение начинается в новой сетке', async ({ page }) => {
  await card(page);
  await page.locator('[data-r="0"][data-i="0"]').hover();
  await page.mouse.down();
  try {
    await page.locator('#bg-start').fill('2026-12-04');
    await expect(page.locator('#bg-note')).toContainText('Ночей вне дат блока: 1');
    const next = page.locator('[data-r="1"][data-i="1"]');
    await next.hover();
    await expect(next).toHaveClass(/sel/);
    await expect(page.locator('.bg-table td.sel')).toHaveCount(1);
  } finally { await page.mouse.up(); }
});

test('поздний ответ полного списка не заменяет блоки с нехваткой', async ({ page }) => {
  const url = path + '?*';
  const short = { ...list, id: 709, title: 'Форум', short: true, missing: 1 };
  await page.route(url, route => {
    const onlyShort = new URL(route.request().url()).searchParams.has('short_only');
    const rows = onlyShort ? [short] : [list, short];
    return route.fulfill({ json: { rows, total: rows.length } });
  });
  await open(page);
  await tab(page, 'blocks');
  const rows = page.locator('#bl-result [data-bl-row]');
  await expect(rows).toHaveCount(2);

  // Ждём завершения самой отрисовки, а не только получения сетевого ответа.
  const pending = Promise.withResolvers();
  const release = Promise.withResolvers();
  await page.route(url, async route => {
    pending.resolve();
    await release.promise;
    await route.fallback();
  }, { times: 1 });
  const previous = page.evaluate(async () => {
    const { renderBlocksTab } = await import('/static/js/modules/stays_blocks.js');
    await renderBlocksTab(document.querySelector('#stays-body'));
  });
  try {
    await pending.promise;
    await page.locator('#bl-short').check();
    await expect(rows).toHaveCount(1);
  } finally {
    release.resolve();
    await previous;
  }
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('Форум');
  await expect(page.locator('#bl-short')).toBeChecked();
});
