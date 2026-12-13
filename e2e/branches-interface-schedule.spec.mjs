import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const schedule = '**/api/schedule?*';
const setRange = page => click(page, '#modal [data-ok]');
const input = (page, id, value) => page.locator('#' + id).fill(value);
test.beforeEach(async ({ page }) => prepare(page));

async function setup(page, group = 'Администрация') {
  const year = 2026, month = 11;
  await page.evaluate(({ year, month }) => { Object.assign(window.state, { year, month }); }, { year, month });
  const data = await (await page.request.get('/api/schedule?year=2026&month=11')).json();
  delete data.colors.inactive;
  data.days[0].double_scope = 'all';
  data.days[0].double_title = 'Праздник';
  data.days[1].double_scope = 'all';
  data.days[1].double_title = '';
  const dates = data.days.map(d => d.date);
  data.rows = data.rows.slice(0, 4);
  const [first, second, third, fourth] = data.rows;
  delete first.blocks;
  Object.assign(first.employee, { schedule_group: group, short_name: '', position: '', full_name: 'Савельев Олег' });
  first.cells = {
    [dates[0]]: { tabel: { code: 'Я' }, shifts: [{ source: 'manual', start_hm: '09:00', end_hm: '18:00', note: 'Замена' }],
      absences: [{ id: 31, start_hm: '10:00', end_hm: '11:00' }] },
    [dates[1]]: { employed: false },
    [dates[2]]: { absences: [{ whole_shift: true, start_hm: '10:00', end_hm: '18:00' }] },
    [dates[3]]: { tabel: { code: 'В' }, editable: false },
    [dates[4]]: { shifts: [{ start_hm: '10:00', end_hm: '16:00', source: 'cycle' }], absences: [] },
    [dates[5]]: {},
  };
  second.employee.schedule_group = '';
  second.blocks = [];
  second.cells = { [dates[0]]: { employed: false } };
  third.blocks = [{ group: 'Техники', start: dates[0], end: null }];
  fourth.blocks = [{ group: 'Дежурные', start: dates[0], end: null }];
  await page.route(schedule, r => r.fulfill({ json: data }));
  await open(page, 'schedule');
  await expect(page.locator('#grid-host')).toContainText('Савельев Олег');
  return i => page.locator('#grid-host .cellbtn[data-emp="' + first.employee.id + '"][data-date="' + dates[i] + '"]');
}

test('печать сохраняет группировку с экрана, двойную оплату, ручные смены и отлучки', async ({ page }) => {
  await setup(page);
  const groups = page.locator('#grid-host .group-row');
  await expect(groups.first()).toContainText('Администрация');
  await expect(page.locator('#grid-host .double-day').first()).toHaveAttribute('title', /Праздник/);
  const url = '**/api/docs/print';
  await page.route(url, r => fail(r, 'Тест без печати'));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#btn-print')]);
  const html = req.postDataJSON().body;
  for (const text of ['×2', '<sup>Р</sup>', '<sup>✂</sup>', 'Выходной', 'за часы', 'Без группы', 'Савельев Олег', 'Администрация']) {
    expect(html).toContain(text);
  }
  expect(html.indexOf('Дежурные')).toBeLessThan(html.indexOf('Техники'));
});

test('редактор различает заметку смены, запрет ручной смены и незаполненный день', async ({ page }) => {
  const cell = await setup(page);
  await page.route('**/api/schedule/timeoff-hours?*', r => r.fulfill({ json: { hours: 7, hours_source: 'Архивный расчёт' } }));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: {} }));
  await cell(0).click();
  await expect(page.locator('#modal')).toContainText('Замена');
  await expect(page.locator('#cell-abs-hours')).toContainText('Архивный расчёт');
  await input(page, 'cell-abs-from', '11:00');
  await input(page, 'cell-abs-until', '13:00');
  await expect(page.locator('#cell-abs-split')).toContainText('Рабочее время дня');
  await input(page, 'cell-abs-until', '09:00');
  await expect(page.locator('#cell-abs-split')).toBeEmpty();
  await input(page, 'cell-abs-from', '');
  await expect(page.locator('#cell-abs-split')).toBeEmpty();
  await page.keyboard.press('Escape');
  await cell(3).click();
  await expect(page.locator('#modal')).toContainText('Ручная смена недоступна');
  await page.keyboard.press('Escape');
  await cell(6).click();
  await expect(page.locator('#modal')).toContainText('не заполнен');
  await click(page, '#cell-sh-save');
  await toast(page, 'Выберите смену из словаря');
  await page.keyboard.press('Escape');
  await click(page, '#btn-range');
  await expect(page.locator('#rg-emps')).toContainText('Савельев Олег');
  await page.keyboard.press('Escape');
  await input(page, 'f-text', 'Неизвестный');
  await expect(page.locator('#grid-host')).toContainText('Сотрудники не найдены');
});

test('сброс за декабрь пропускает закрытых сотрудников при переходе из января', async ({ page }) => {
  await page.evaluate(() => { Object.assign(window.state, { year: 2027, month: 1 }); });
  await open(page, 'schedule');
  await expect(page.locator('#grid-host table')).toBeVisible();
  const [request] = await Promise.all([page.waitForRequest(schedule), click(page, '#m-prev')]);
  expect(Object.fromEntries(new URL(request.url()).searchParams)).toMatchObject({ year: '2026', month: '12' });
  await page.route('**/api/schedule/reset-month', r => r.fulfill({ json: { cleared: 0, absences_cleared: 0, skipped_employees: 3 } }));
  await click(page, '#btn-clear');
  await click(page, '[data-yes]');
  await toast(page, 'пропущено закрытых сотрудников: 3');
});

test('диапазон не отправляется без вида отсутствия или кода', async ({ page }) => {
  await page.route('**/api/shift-types/tabel-codes', r => r.fulfill({ json: {} }));
  await page.evaluate(async () => {
    const { openRangeModal } = await import('/static/js/modules/timesheet_layers.js');
    openRangeModal('tabel', (await import('/static/js/modules/tabel.js')).loadTabel);
  });
  await expect(page.locator('#rg-code')).toContainText('нет кодов отсутствий');
  await page.locator('#rg-emps input').first().check();
  await setRange(page);
  await toast(page, 'Выберите код отсутствия');
  await page.keyboard.press('Escape');
  await page.evaluate(async () => {
    const { openRangeModal } = await import('/static/js/modules/timesheet_layers.js');
    window.state.shiftTypes = window.state.shiftTypes.filter(x => x.kind !== 'absence');
    openRangeModal('schedule', (await import('/static/js/modules/timesheet_layers.js')).loadSchedule);
  });
  await expect(page.locator('#modal')).toContainText('нет вида в словаре смен');
  await page.locator('#rg-emps input').first().check();
  await setRange(page);
  await toast(page, 'Нет вида «за счёт часов»');
});

test('диапазон отсутствия в Табеле проверяет даты и исключает вид смены', async ({ page }) => {
  await page.route('**/api/shift-types/tabel-codes', r => r.fulfill({ json: { codes: [{ code: 'ОТ', carries_hours: false }] } }));
  await open(page, 'timesheet');
  await expect(page.locator('#tb-body table')).toBeVisible();
  await page.getByRole('button', { name: 'Назначить отсутствие', exact: true }).click();
  await page.locator('#rg-emps input').first().check();
  await input(page, 'rg-from', '2026-11-11');
  await input(page, 'rg-to', '2026-11-01');
  await setRange(page);
  await toast(page, 'Проверьте даты периода');
  await input(page, 'rg-to', '2026-11-12');
  const url = '**/api/schedule/range-absence';
  await page.route(url, r => r.fulfill({ json: { ok: true, written: 2, mode: 'tabel' } }));
  const [req] = await Promise.all([page.waitForRequest(url), setRange(page)]);
  expect(req.postDataJSON()).toMatchObject({ code: 'ОТ', shift_type_id: null, first: '2026-11-11', last: '2026-11-12' });
  await toast(page, 'ячеек Табеля');
});

test('печать не отправляет пустую страницу до получения первого месяца', async ({ page }) => {
  const gate = Promise.withResolvers();
  const jobs = [];
  await page.route(schedule, async r => { await gate.promise; await r.continue(); });
  await page.route('**/api/docs/print', r => { jobs.push(r.request().url()); return fail(r, 'Нет данных'); });
  try {
    await Promise.all([page.waitForRequest(schedule), open(page, 'schedule')]);
    await page.locator('#btn-print').press('Enter');
  } finally { gate.resolve(); }
  await expect(page.locator('#grid-host table')).toBeVisible();
  expect(jobs).toEqual([]);
});

test('после изменения состава месяца не показывается прежнее имя в открытой ячейке', async ({ page }) => {
  const cell = await setup(page);
  await cell(4).click();
  await expect(page.locator('#modal')).toContainText('Савельев Олег');
  await page.route('**/api/schedule/absence', r => r.fulfill({ json: {} }));
  await page.route(schedule, async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, rows: [] } });
  });
  await click(page, '#cell-abs-shift');
  await expect(page.locator('#grid-host')).not.toContainText('Савельев Олег');
  await expect(page.locator('#modal')).toContainText('Сотрудник');
  await expect(page.locator('#modal')).not.toContainText('Савельев Олег');
});

test('пустые ответы справочников не ломают легенду и выбор сотрудников на период', async ({ page }) => {
  await setup(page);
  await page.route('**/api/shift-types', r => r.fulfill({ status: 204 }));
  await page.route('**/api/employees', r => r.fulfill({ status: 204 }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await input(page, 'f-text', 'Савельев');
  await expect(page.locator('#grid-host .emp-row')).toHaveCount(1);
  await page.route('**/api/shift-types', r => r.fulfill({ json: [] }));
  await page.evaluate(async () => {
    await (await import('/static/js/app.js')).loadDirectory();
    (await import('/static/js/modules/timesheet_layers.js')).openRangeModal('tabel', (await import('/static/js/modules/tabel.js')).loadTabel);
  });
  await expect(page.locator('#rg-emps')).toBeVisible();
  await expect(page.locator('#rg-emps input')).toHaveCount(0);
});

test('фоновые загрузчики заполняют кэш до первого открытия вкладок графика', async ({ page }) => {
  const result = await page.evaluate(async () => {
    const { loadSchedule } = await import('/static/js/modules/timesheet_layers.js');
    const { loadTabel } = await import('/static/js/modules/tabel.js');
    const { loadMgmt } = await import('/static/js/modules/mgmt.js');
    const { loadFact } = await import('/static/js/modules/fact.js');
    await Promise.all([loadSchedule(), loadTabel(), loadMgmt(), loadFact()]);
    const { grid, tabel, mgmt, factMonth } = window.state;
    return [grid, tabel, mgmt, factMonth].map(x => Array.isArray(x?.rows));
  });
  expect(result).toEqual([true, true, true, true]);
  await expect(page.locator('#view-today.active')).toBeVisible();
  await expect(page.locator('#view-grafik')).toBeEmpty();
});

test('при отсутствии строк в ответе графика поиск и легенда остаются доступны', async ({ page }) => {
  await page.route(schedule, async r => {
    const data = await (await r.fetch()).json();
    delete data.rows;
    await r.fulfill({ json: data });
  });
  await open(page, 'schedule');
  await expect(page.locator('#grid-host')).toContainText('Сотрудники не найдены');
  await expect(page.locator('#f-text')).toBeEnabled();
});

test('отсутствие данных дня не выдаётся за редактируемые пустые ячейки, доступен повтор', async ({ page }) => {
  await page.route(schedule, async r => {
    const data = await (await r.fetch()).json();
    delete data.rows[0].cells;
    await r.fulfill({ json: data });
  }, { times: 1 });
  await open(page, 'schedule');
  await expect(page.locator('#view-grafik')).toContainText('Раздел не загрузился');
  expect(await page.evaluate(() => window.state.grid === null)).toBe(true);
  await page.locator('#view-grafik').getByRole('button', { name: 'Повторить' }).click();
  await expect(page.locator('#grid-host .emp-row').first()).toBeVisible();
});

test('неудачная загрузка словаря не мешает просмотру месяца', async ({ page }) => {
  await page.route('**/api/shift-types', r => r.fulfill({ json: [] }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await page.route('**/api/shift-types', r => fail(r, 'Нет словаря'));
  await open(page, 'schedule');
  await expect(page.locator('#grid-host table')).toBeVisible();
  expect(await page.evaluate(() => window.state.shiftTypes)).toEqual([]);
});

test('название группы constructor отображается и печатается как обычный текст', async ({ page }) => {
  await setup(page, 'constructor');
  await expect(page.locator('#grid-host .group-row').filter({ hasText: 'constructor' })).toBeVisible();
  const url = '**/api/docs/print';
  await page.route(url, r => fail(r, 'Без печати'));
  const [request] = await Promise.all([page.waitForRequest(url), click(page, '#btn-print')]);
  expect(request.postDataJSON().body).toContain('constructor');
});
