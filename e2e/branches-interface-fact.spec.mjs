import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const month = '**/api/fact/month?*';
const day = '**/api/fact/day?*';
const sessions = '**/api/fact/sessions?*';
const mode = (page, value) => click(page, '#fc-mode [data-mode=' + value + ']');

test.beforeEach(async ({ page }) => prepare(page));

test('категории одинаковой длины сохраняют порядок, у единственной категории тон нулевой', async ({ page }) => {
  const list = await page.evaluate(async () => {
    const { fgCategoryBands } = await import('/static/js/modules/fact.js');
    const categories = [{ code: 'Утро', start: '00:00', end: '12:00' }, { code: 'Вечер', start: '12:00', end: '00:00' }];
    return [fgCategoryBands(categories), fgCategoryBands(categories.slice(0, 1))];
  });
  expect(list[0].map(x => [x.code, x.tone])).toEqual([['Утро', 0], ['Вечер', 1]]);
  expect(list[1][0].tone).toBe(0);
});

test('месячная диаграмма с ночным окном, открытой сессией и днём вне штата', async ({ page }) => {
  await page.route(month, async r => {
    const data = await (await r.fetch()).json();
    const [first, second] = data.days;
    data.categories = [{ code: 'День', start: '08:00', end: '20:00' }];
    data.rows = [{ employee: { short_name: 'Белов' }, days: {
      [first.date]: { out_of_staff: true, tabel: 'Скрыто' },
      [second.date]: { window: ['22:00', '06:00'], tabel: 'Н 8' },
    }, sessions: [{ start: second.date + 'T22:00:00', end: null }] }];
    await r.fulfill({ json: data });
  });
  await open(page, 'fact');
  await expect(page.locator('#fm-names')).toContainText('Белов');
  await expect(page.locator('#fm-body')).not.toContainText('Скрыто');
  await expect(page.locator('#fm-body rect[stroke-dasharray="4 3"] title')).toContainText('идёт сейчас');
  await mode(page, 'month');
  await expect(page.locator('#fm-meta')).toContainText('День 08:00–20:00');
});

// Уход в следующем месяце недоступен при чтении предыдущего. Первый день
// следующего месяца получает время прихода из предшествующей отметки.
for (const [start, next] of [['2026-11-30', '2026-12-01'], ['2025-12-31', '2026-01-01']]) {
  test('граница месяца ' + start + ' разбивает ночь на два и шесть часов', async ({ page }) => {
    await page.route(month, async route => {
      const data = await (await route.fetch()).json();
      const previous = data.days.at(-1).date === start;
      const days = Object.fromEntries(data.days.map(day => [day.date, {
        tabel: '', window: null, absences: [], out_of_staff: false, color: '#607080',
      }]));
      const arrival = start + 'T22:00+03:00';
      data.rows = [
        { employee: { short_name: 'Орлова' }, days, sessions: [
          { start: arrival, end: previous ? null : next + 'T06:00+03:00', open: previous },
        ] },
        // Уход ровно в полночь не создаёт сессию в следующем месяце.
        { employee: { short_name: 'Зотов' }, days, sessions: previous
          ? [{ start: arrival, end: null, open: true }] : [] },
      ];
      data.categories = [{ code: 'ДЯ', start: '06:00', end: '22:00' }, { code: 'ДН', start: '22:00', end: '06:00' }];
      await route.fulfill({ json: data });
    });
    await page.evaluate(iso => {
      const [year, month] = iso.split('-').map(Number);
      Object.assign(window.state, { year, month });
    }, start);
    await open(page, 'fact');
    const bars = page.locator('#fm-body svg rect:has(title)');
    await expect(page.locator('#fm-names')).toContainText('Орлова');
    await expect(bars).toHaveCount(2);
    const lastDay = Number(start.slice(-2));
    const geometry = el => {
      const { x, width } = el.getBBox();
      const total = el.ownerSVGElement.viewBox.baseVal.width;
      return { left: x / total, right: (x + width) / total, ratio: width / total };
    };
    for (const rect of await bars.all()) {
      await expect(rect.locator('title')).toContainText('до конца месяца');
      await expect(rect.locator('title')).not.toContainText('идёт сейчас');
      const { right, ratio } = await rect.evaluate(geometry);
      expect(right).toBeCloseTo(1, 4);
      expect(ratio * lastDay * 24).toBeCloseTo(2, 1);
    }
    await click(page, '#fm-next');
    await expect(page.locator('#fm-names')).toContainText('Орлова');
    await expect(bars).toHaveCount(1);
    await expect(bars.locator('title')).toContainText('Орлова');
    await expect(bars.locator('title')).toContainText('06:00');
    const { left, ratio } = await bars.evaluate(geometry);
    expect(left).toBe(0);
    expect(ratio * 31 * 24).toBeCloseTo(6, 1); // декабрь и январь
  });
}

test('ночная сессия из прошлого месяца не мешает показать выход без плановой смены', async ({ page }) => {
  await page.route(month, async route => {
    const data = await (await route.fetch()).json();
    const [first, second] = data.days;
    const previous = new Date(Date.parse(first.date + 'T00:00:00Z') - 86400000).toISOString().slice(0, 10);
    // Месячный API возвращает полное время сессии, а календарь — только за выбранный месяц.
    data.categories = [{ code: 'День', start: '08:00', end: '20:00' }];
    const days = Object.fromEntries(data.days.map(day => [day.date, {
      tabel: '', window: null, absences: [], out_of_staff: false, color: '#607080',
    }]));
    data.rows = [{ employee: { short_name: 'Котов' }, days, sessions: [
      { start: previous + 'T22:00+03:00', end: first.date + 'T06:00+03:00', open: false },
      { start: second.date + 'T09:00+03:00', end: second.date + 'T12:00+03:00', open: false },
    ] }];
    await route.fulfill({ json: data });
  });
  await open(page, 'fact');
  const title = page.locator('#fm-body rect title').filter({ hasText: '09:00–12:00' });
  await expect(title).toHaveText(/^Котов · .+ · 09:00–12:00$/);
  await expect(page.locator('#fm-body rect[stroke-dasharray="4 3"]')).toHaveCount(0);
});

test('суточная таблица показывает часть ночной сессии, недостачу и отдельную переработку', async ({ page }) => {
  await page.route(day, async r => {
    const data = await (await r.fetch()).json();
    const card = { timesheet_value: 'Я 8', plan_minutes: 480, work_minutes: 450, fact_minutes: 450, debt_minutes: 30 };
    const row = { employee: { id: 197, short_name: 'Серова' }, marks: [{ kind: 'out', at: '07:30', rounded: '07:30' }],
      segments: [{ start: '00:00', end: '07:30', crosses_midnight: true }], card };
    data.granularity = 'half_month';
    data.rows = [row, { ...row, employee: { id: 198 }, segments: [], card: {
      ...card, debt_minutes: 0, codes: { ДЯ: 60 }, overtime_minutes: 60,
    } }, { ...row, employee: { id: 199 }, card: { ...card, overtime_minutes: 30, pays_overtime: true } },
    { ...row, employee: { id: 200 }, card: null }];
    await r.fulfill({ json: data });
  });
  await open(page, 'fact');
  await mode(page, 'numbers');
  const table = page.locator('#fd-body');
  for (const text of ['−0,5', 'ДЯ 1', 'перераб. 0,5', 'Нет данных расчёта', 'половина месяца']) await expect(table).toContainText(text);
  await expect(table.locator('.seg-chip').first()).toHaveAttribute('title', /пересекает полночь/);
  await page.locator('#fd-date').fill('');
  await expect(table).toContainText('Серова');
});

test('повторный приход без ухода оставляет открытой только вторую сессию дня', async ({ page }) => {
  await page.route(day, async route => {
    const data = await (await route.fetch()).json();
    data.rows = [{
      employee: { id: 201, short_name: 'Белова' },
      marks: [
        { kind: 'in', at: '08:00', rounded: '08:00' },
        { kind: 'out', at: '12:00', rounded: '12:00' },
        { kind: 'in', at: '13:00', rounded: '13:00' },
      ],
      segments: [
        { start: '08:00', end: '12:00', open: false, crosses_midnight: false },
        { start: '13:00', end: null, open: true, crosses_midnight: null },
      ],
      card: { timesheet_value: 'Я 8', plan_minutes: 480, work_minutes: 240, fact_minutes: 240, flags: [] },
    }];
    await route.fulfill({ json: data });
  });
  await open(page, 'fact');
  await mode(page, 'numbers');
  const row = page.locator('#fd-body tr[data-emp="201"]');
  await expect(row.locator('.seg-chip')).toHaveText(['08:00–12:00', '13:00–…']);
  await expect(row.locator('.seg-chip.open')).toHaveText('13:00–…');
  await expect(row.locator('.seg-chip.open')).toHaveAttribute('title', 'Сессия не закрыта отметкой «Ушёл»');
  await expect(row.locator('.seg-chip:not(.open)')).toHaveAttribute('title', 'Сопряжённая сессия после округления');
});

test('пустые месяц, день и сессии различаются от отсутствующего выбора сотрудника', async ({ page }) => {
  await page.route(month, r => r.fulfill({ json: { rows: [] } }));
  let all = true;
  await page.route(day, async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, all_employees: all, rows: [] } });
  });
  await open(page, 'fact');
  await expect(page.locator('#fm-body')).toContainText('Нет сотрудников в периоде');
  await mode(page, 'numbers');
  await expect(page.locator('#fd-body')).toContainText('никто не трудоустроен');
  all = false;
  await click(page, '#fd-prev');
  await expect(page.locator('#fd-body')).toContainText('Нет данных');
  await page.evaluate(() => { window.state.employees = []; });
  await page.route('**/api/employees', r => r.fulfill({ json: [] }));
  await mode(page, 'sessions');
  await expect(page.locator('#fc-body')).toContainText('Выберите сотрудника');
  await mode(page, 'month');
  await page.route('**/api/employees', r => r.fulfill({ json: [{ id: 92, full_name: 'Петров Иван' }] }));
  await page.route(sessions, r => r.fulfill({ json: { employee: {}, sessions: [] } }));
  await mode(page, 'sessions');
  await expect(page.locator('#fc-body')).toContainText('Сессий в диапазоне нет');
  await expect(page.locator('#fc-emp')).toHaveValue('92');
});

test('сессия за пределами выбранных дат показывает обе границы и полное имя', async ({ page }) => {
  await page.route(sessions, r => r.fulfill({ json: { employee: { full_name: 'Анна Смирнова' }, sessions: [
    { start_local: '2026-09-30T22:30:00', end_local: '2026-10-02T06:00:00',
      started_before_range: true, closed_after_range: true, minutes: 1890 },
  ] } }));
  await open(page, 'fact');
  await mode(page, 'sessions');
  const table = page.locator('#fc-body');
  await expect(table).toContainText('Анна Смирнова');
  await expect(table).toContainText('закрыта после диапазона');
  await expect(table.locator('.badge')).toHaveCount(2);
});

for (const [name, url, button, result] of [['numbers', day, '#fd-prev', '#fd-body'], ['sessions', sessions, '#fc-go', '#fc-body']]) {
  for (const error of [false, true]) {
    test('повтор запроса ' + name + ' отбрасывает поздний ' + (error ? 'отказ' : 'ответ'), async ({ page }) => {
      const gate = Promise.withResolvers();
      await open(page, 'fact');
      await page.route(url, async route => {
        await gate.promise;
        return error ? fail(route, 'Прежняя ошибка') : route.fulfill({ json: null });
      }, { times: 1 });
      const [req] = await Promise.all([page.waitForRequest(url), mode(page, name)]);
      try {
        await page.route(url, route => fail(route, 'Второй запрос'));
        await Promise.all([page.waitForResponse(url), page.locator(button).press('Enter')]);
      } finally { gate.resolve(); }
      await (await req.response()).finished();
      await expect(page.locator(result)).toContainText('Второй запрос');
    });
  }
}

test('правило План=Факт видно в дне, сессии без тела не показывают прежние данные', async ({ page }) => {
  await page.route(day, async r => {
    const data = await (await r.fetch()).json();
    data.rows = [{ employee: { id: 74, short_name: 'Антонов' }, marks: [], segments: [], card: {
      plan_equals_fact: true, timesheet_value: 'К', plan_minutes: 0, work_minutes: 0, fact_minutes: 0, flags: [],
    } }];
    await r.fulfill({ json: data });
  });
  await open(page, 'fact');
  await mode(page, 'numbers');
  await expect(page.locator('#fd-body .badge.info')).toHaveText('П=Ф');
  await page.route(sessions, r => r.fulfill({ status: 204 }));
  const [reply] = await Promise.all([page.waitForResponse(sessions), mode(page, 'sessions')]);
  await reply.finished();
  await expect(page.locator('#fc-body')).toBeEmpty();
});

test('собственные сессии без справочника сотрудников и имени в профиле', async ({ page }) => {
  await page.route('**/api/auth/me', async r => {
    const me = await (await r.fetch()).json();
    await r.fulfill({ json: { ...me, user: { ...me.user, employee_id: 92, name: '' },
      permissions: me.permissions.filter(p => p !== 'employees.view') } });
  });
  await page.reload();
  await expect(page.locator('#view-today.active')).toBeVisible();
  await page.route(sessions, r => r.fulfill({ json: { employee: {}, sessions: [
    { start_local: '2026-11-05T09:00:00', end_local: null, open: true },
  ] } }));
  await open(page, 'fact');
  await mode(page, 'sessions');
  await expect(page.locator('#fc-emp option')).toHaveText('я');
  await expect(page.locator('#fc-body')).toContainText('открыта');
});

test('ошибка перечитывания списка не стирает сохранённый справочник', async ({ page }) => {
  await page.route('**/api/employees', r => r.fulfill({ json: [{ id: 92, active: false, full_name: 'Петров Иван' }] }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await page.route('**/api/employees', r => fail(r, 'Список временно недоступен'));
  await open(page, 'fact');
  await mode(page, 'sessions');
  await expect(page.locator('#fc-body')).toContainText('Выберите сотрудника');
  expect(await page.evaluate(() => window.state.employees.map(e => e.id))).toEqual([92]);
});
