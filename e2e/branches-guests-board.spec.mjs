import { expect, test } from './fixtures.mjs';
import { click, open, prepare, tab, fail } from './visits.mjs';

const day = '2026-12-09';
const path = '**/api/stays/day?*';
const butlers = '**/api/stays/board/butlers?*';
const occupancy = '**/api/stays/occupancy?*';
const row = { reservation_id: 851, label: 'Вилла', unit: 'Вилла', guests: [{ name: 'Орлов' }], cover_status: 'covered' };
const butler = escort => ({ name: 'Иванов', employee_id: 804, escort,
  cells: [{ day, duty: 'work', load: 1, units: [row], guests: ['Орлов'], warnings: ['need_replacement', 'extra_shift'] }] });
const request = async (page, url, action) => {
  const [res] = await Promise.all([page.waitForResponse(url), action()]);
  await res.finished();
  return new URL(res.url()).searchParams;
};

test.beforeEach(async ({ page }) => {
  await prepare(page);
  await open(page);
  await expect(page.locator('#view-stays .sb-grid')).toBeVisible();
});

test('батлер вне списка, пустая смена и кандидаты без примечаний', async ({ page }) => {
  const board = { days: [day], rows: [{ ...butler(false), employee_id: 803 }, butler(true)], limit: 4 };
  await page.route(butlers, r => r.fulfill({ json: board }));
  await page.route(path, r => r.fulfill({ json: { in_house: [row] } }));
  const candidates = '**/api/stays/coverage/candidates?*';
  await page.route(candidates, r => r.fulfill({ json: [] }));
  await tab(page, 'butlers');
  await expect(page.locator('.bb-grid')).toContainText('не в списке');
  await expect(page.locator('.bb-grid')).toContainText('extra_shift');
  await click(page, '[data-bb-emp="803"]');
  await expect(page.locator('#modal')).toContainText('extra_shift');
  await expect(page.locator('#bb-assign')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await click(page, '[data-bb-emp="804"]');
  await click(page, '#bb-assign');
  await expect(page.locator('#bb-assign-box')).toContainText('Все гости дня уже с батлерами');
  await click(page, '[data-replace-res="851"]');
  await expect(page.locator('#modal')).toContainText('Свободных на смене в пределах лимита нет');
  await page.keyboard.press('Escape');
  await page.route(candidates, r => r.fulfill({ json: [{ employee_id: 809, name: 'Петров', knows_guest: false, load_after: 3 }] }));
  await click(page, '[data-bb-emp="804"]');
  await click(page, '[data-replace-res="851"]');
  await expect(page.locator('[data-pick="809"]')).toBeVisible();
  await expect(page.locator('#modal')).not.toContainText('знает гостя');
  await page.keyboard.press('Escape');
  await page.route(butlers, r => r.fulfill({ json: { ...board, rows: [] } }));
  await tab(page, 'butlers');
  await expect(page.locator('#stays-body')).toContainText('Сопровождают гостей» пуст');
});

test('табло без имён скрывает номер незаезда и не открывает OOO', async ({ page }) => {
  const ooo = { kind: 'ooo', id: 111, events: ['starts', 'ends'], unit: '102', start: day, end: day,
    start_half: 'AM', end_half: 'PM', title: '' };
  const data = { visibility: 'occupancy', date: day, arrivals: [{ ...row, guests_count: 1, status: 'pending_review' }], departures: [], attention: [ooo],
    in_house: [], no_show: [{ reservation_id: 14, number: 'Секрет' }], totals: {} };
  await page.route(path, r => r.fulfill({ json: data }));
  await tab(page, 'day');
  await expect(page.locator('[data-db-row="14"]')).toHaveText('бронь');
  await expect(page.locator('[data-db-row="851"]')).toContainText('pending_review');
  await expect(page.locator('[data-db-row="851"]')).not.toContainText('Орлов');
  const params = await request(page, path, () => click(page, '#sf-esc'));
  expect(params.get('escorted_only')).toBe('1');
  await click(page, '[data-dtab=attention]');
  const item = page.locator('[data-db-ooo="111"]');
  for (const text of ['заканчивается', 'без причины', 'с утра', 'до вечера']) await expect(item).toContainText(text);
  await item.click();
  await expect(page.locator('#modal')).toBeHidden();
  await page.route(path, r => r.fulfill({ json: { ...data, arrivals: [], visibility: 'full', no_show: [{ reservation_id: 14 }] } }));
  await click(page, '[data-dtab=arrivals]');
  await expect(page.locator('[data-db-row="14"]')).toContainText('#14');
});

test('сводная загрузка различает корень дерева, архивный узел и объекты без узла', async ({ page }) => {
  const values = { total: 2, guests: 1, living: 1, arrivals: 0, departures: 0, ooo: 0, blocks: 0, free: 1, pct: 0.5 };
  const total = { path: ['Все'], days: [values] };
  const nodes = [{ ...total, group_id: 991, path: ['Отель', 'Виллы'] }, { ...total, path: [], group_id: null }];
  await page.route(occupancy, r => r.fulfill({ json: { days: [day], nodes, total } }));
  await tab(page, 'occupancy');
  const grid = page.locator('.oc-grid');
  await expect(grid).toContainText('Отель');
  expect((await request(page, occupancy, () => click(page, '#sf-esc'))).get('escorted')).toBe('1');
  await click(page, '[data-oc-toggle=none]');
  await expect(page.locator('[data-oc-group=none] [data-oc-living]')).toHaveCount(0);
  await page.locator('[data-oc-group=none] .oc-cell').nth(1).click();
  await expect(grid).toBeVisible();
  await click(page, '[data-oc-group=total] [data-oc-living]');
  await expect(page.locator('#view-stays [data-stab=units]')).toHaveAttribute('aria-pressed', 'true');
  await tab(page, 'occupancy');
  await click(page, '[data-oc-toggle="991"]');
  await click(page, '[data-oc-node="991"]');
  await expect(page.locator('#view-stays [data-stab=units]')).toHaveAttribute('aria-pressed', 'true');
  await page.route(occupancy, r => r.fulfill({ json: { days: [day], nodes: [], total } }));
  await tab(page, 'occupancy');
  await expect(grid).toContainText('Фонд пуст');
});

for (const [screen, url, data] of [['butlers', butlers, { days: [day], rows: [], limit: 4 }],
  ['occupancy', occupancy, { days: [day], nodes: [] }]]) {
  test('ответ старой вкладки ' + screen + ' не вытесняет брони', async ({ page }) => {
    const gate = Promise.withResolvers();
    await page.route(url, async r => { await gate.promise; await r.fulfill({ json: data }); });
    const [req] = await Promise.all([page.waitForRequest(url), tab(page, screen)]);
    try {
      await tab(page, 'bookings');
      await expect(page.locator('#bk-total')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await expect(page.locator('#bk-total')).toBeVisible();
  });
}

test('ошибка загрузки фонда после ухода с шахматки не оставляет кнопку повторной загрузки', async ({ page }) => {
  const gate = Promise.withResolvers();
  const url = '**/api/stays/fund';
  await page.route(url, async r => { await gate.promise; await fail(r, 'Ошибка прежней вкладки'); });
  const [req] = await Promise.all([page.waitForRequest(url), tab(page, 'day')]);
  try { await open(page, 'today'); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#view-today')).toBeVisible();
  await expect(page.locator('#stays-body')).not.toContainText('Ошибка прежней вкладки');
});

test('очистка даты возвращает табло к текущему дню сервера', async ({ page }) => {
  const data = { date: day, arrivals: [], departures: [], attention: [], in_house: [], no_show: [], totals: {} };
  await page.route(path, r => r.fulfill({ json: data }));
  await tab(page, 'day');
  const date = page.locator('#db-date');
  await expect(date).toHaveValue(day);
  const params = await request(page, path, () => date.clear());
  expect(params.has('date')).toBe(false);
  await expect(date).toHaveValue(day);
});

test('опоздавший справочник не запускает загрузку табло после смены вкладки', async ({ page }) => {
  const gate = Promise.withResolvers();
  await tab(page, 'day');
  await expect(page.locator('#db-next')).toBeVisible();
  let days = 0;
  const fund = '**/api/stays/fund';
  await page.route(path, r => { days++; return fail(r, 'Устаревшее табло'); });
  await page.route(fund, async r => { await gate.promise; return r.continue(); });
  const [req] = await Promise.all([page.waitForRequest(fund), page.evaluate(async () => {
    const { invalidateStaysFund } = await import('/static/js/modules/stays.js');
    invalidateStaysFund();
    document.querySelector('#db-next').click();
  })]);
  try { await tab(page, 'bookings'); }
  finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#bk-total')).toBeVisible();
  expect(days).toBe(0);
});

test('стрелка до завершения перехода к сегодняшней дате опирается на открытый день', async ({ page }) => {
  const data = { date: day, arrivals: [], departures: [], attention: [], in_house: [], no_show: [], totals: {} };
  await page.route(path, r => r.fulfill({ json: data }));
  await tab(page, 'day');
  const date = page.locator('#db-date');
  await expect(date).toHaveValue(day);
  const gate = Promise.withResolvers();
  await page.route(path, async r => { await gate.promise; await r.fulfill({ json: data }); }, { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '#db-today')]);
  const next = '2026-12-10';
  try {
    await page.route(path, r => r.fulfill({ json: { ...data, date: next } }));
    const params = await request(page, path, () => click(page, '#db-next'));
    expect(params.get('date')).toBe(next);
    await expect(date).toHaveValue(next);
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(date).toHaveValue(next);
});
