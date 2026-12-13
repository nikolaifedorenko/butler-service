import { expect, test } from './fixtures.mjs';
import { click, open, prepare, tab, toast } from './visits.mjs';

test('без сессии и при повреждении локального хранилища наборы фильтров недоступны', async ({ page }) => {
  await page.goto('/');
  const results = await page.evaluate(async () => {
    const { staysSaveFilter, staysSavedFilters } = await import('/static/js/modules/stays_filters.js');
    return [staysSaveFilter('', {}), staysSaveFilter('Личные', {}), staysSavedFilters()];
  });
  expect(results).toEqual([false, false, []]);
  await prepare(page);
  const list = await page.evaluate(async () => {
    const { staysSavedFilters } = await import('/static/js/modules/stays_filters.js');
    localStorage.setItem('stays.filters.' + window.state.user.id, '{}');
    return staysSavedFilters();
  });
  expect(list).toEqual([]);
});

test('неполная сортировка в сохранённом наборе не меняет параметры шахматки', async ({ page }) => {
  await prepare(page);
  await page.evaluate(() => {
    localStorage.setItem('stays.filters.' + window.state.user.id, JSON.stringify([
      { name: 'Прошлый', filters: { escorted: true } },
      { name: 'В обратном порядке', filters: {}, sort: { by: 'label', dir: 'desc', grouped: false } },
    ]));
  });
  await open(page);
  const saved = page.locator('#sf-saved');
  await click(page, '#view-stays .sf-toggle');
  await click(page, '#sf-del');
  await toast(page, 'Выберите набор в списке');
  await click(page, '#sf-save');
  await toast(page, 'Введите имя набора');
  for (const name of ['В обратном порядке', 'Прошлый']) {
    await Promise.all([page.waitForResponse('**/api/stays/board/units?*'), saved.selectOption(name)]);
    await expect(page.locator('#sb-sort')).toHaveValue('label');
    await expect(page.locator('#sb-grouped')).not.toBeChecked();
  }
  await expect(page.locator('#sf-esc')).toBeChecked();
  await saved.selectOption('');
  await expect(page.locator('#sf-esc')).toBeChecked();
  await page.evaluate(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('Доступ запрещён', 'SecurityError'); } });
  });
  await page.locator('#sf-save-name').fill('Новый набор');
  await click(page, '#sf-save');
  await toast(page, 'Браузер не даёт сохранить набор');
  await expect(page.locator('#sf-esc')).toBeChecked();
});

test('незаполненные этажи и совпадающие названия не делают порядок случайным', async ({ page }) => {
  await prepare(page);
  const orders = await page.evaluate(async () => {
    const { staysSortRows } = await import('/static/js/modules/stays_filters.js');
    const rows = [6, 2, 5, 1].map(unit_id => ({ unit_id, label: 'Объект', group_path: [unit_id % 2 + 1],
      category_id: 3, floor: unit_id === 5 ? '2' : '' }));
    const order = options => staysSortRows(rows, options).map(r => r.unit_id);
    return [order(), order({ by: 'floor', grouped: false }), order({ by: 'category', grouped: false }),
      order({ by: 'старое значение' }), rows.map(r => r.unit_id)];
  });
  expect(orders).toEqual([[2, 6, 1, 5], [5, 1, 2, 6], [1, 2, 5, 6], [2, 6, 1, 5], [6, 2, 5, 1]]);
});

test('панель сохраняет выбранный архивный VIP-код и только используемые виды', async ({ page }) => {
  await prepare(page);
  await page.evaluate(async () => {
    const { filterPanelTemplate } = await import('/static/js/modules/stays_filters.js');
    const { staysEmptyFilters } = await import('/static/js/modules/stays.js');
    const { render } = await import('/static/js/ui/html.js');
    const host = document.createElement('section');
    host.id = 'test-panel';
    document.querySelector('#view-today').prepend(host);
    const fund = { groups: [], categories: [{ id: 4, kind_id: 3, code: 'VIP' }],
      kinds: [{ id: 3, title: 'Корпус', archived: true }, { id: 7, title: 'Вилла', archived: true }],
      vip_codes: [{ id: 5, code: '03', archived: true }] };
    const paint = filters => render(filterPanelTemplate(filters.vip_code_ids.length ? fund : {
      groups: [], categories: [],
    }, filters, paint), host);
    paint({ ...staysEmptyFilters(), vip_code_ids: [5] });
  });
  const panel = page.locator('#test-panel');
  await expect(panel.locator('.chip')).toContainText('03 (в архиве)');
  await expect(panel.locator('[data-sf-kind="3"]')).toHaveCount(1);
  await expect(panel.locator('[data-sf-kind="7"]')).toHaveCount(0);
  const list = panel.locator('[data-sf-dd=flag]');
  await list.locator('summary').click();
  await expect(list.locator('.sf-list')).toHaveText('нет');
  await list.locator('summary').press('Escape');
  await list.locator('summary').click();
  await expect(list).not.toHaveAttribute('open', '');
  await panel.locator('.chip-x').click();
  await expect(panel.locator('[data-sf-vipcode]')).toHaveCount(0);
});

test('уход со страницы отменяет отложенный поиск', async ({ page }) => {
  await prepare(page);
  await open(page);
  await tab(page, 'bookings');
  await page.clock.install();
  const searches = [];
  page.on('request', req => {
    if (req.url().includes('/bookings?') && new URL(req.url()).searchParams.has('q')) searches.push(req.url());
  });
  await page.locator('#sf-q').fill('Кузнецов');
  await tab(page, 'ooo');
  await expect(page.locator('#oo-result')).toBeVisible();
  await page.clock.fastForward(500);
  expect(searches).toEqual([]);
});
