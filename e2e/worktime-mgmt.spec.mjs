import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.beforeEach(async ({ page }) => prepare(page));
const url = '**/api/mgmt?*';
async function period(page) {
  const data = await (await page.request.get('/api/mgmt?year=2026&month=11')).json();
  const [first, second] = data.days;
  const row = {
    employee: { id: 742, short_name: 'Иванов', full_name: 'Иванов Иван', group: 'Смена 1' },
    state: { closed: false }, days: [{ day: second, timesheet_value: 'Я 8', plan_hours: 8, timesheet_plan_hours: 8,
      fact_minutes: 600, work_minutes: 480, overtime_minutes: 120, pays_overtime: true, codes: { ДН: 120 },
      flags: [{ code: 'late', title: 'Опоздание', hint: 'После начала смены' }] }], out_of_staff_days: [first],
    ut: { [second]: { ДН: 120 } }, totals: { ДН: 120 },
    bank: { open: 0, open_normalized: 0, open_h: 0, paid: 0, closed: 0, closed_h: 0, adjustments_h: 0, credited_h: 0 },
    debt: { total_h: 0, residual_h: 0 }, deferred: [{ tariff: 'ДН', hours: 1, source_day: second }],
    cuts: [{ tariff: 'ДН', source_day: second, placed_day: data.days[2], taken_minutes: 60, paid_minutes: 60 }],
    exceptions: [{ text: 'Проверить остаток банка' }], trace: [{ step: 1, code: 'TEST', text: 'Шаг проверки' }],
  };
  await page.route(url, r => r.fulfill({ json: { ...data, rows: [row], can_close: true, can_recalculate: true } }));
  await page.evaluate(() => { Object.assign(window.state, { year: 2026, month: 11 }); });
  await open(page, 'mgmt');
  await expect(page.locator('#ut-body tr[data-emp="742"]')).toContainText('не в штате');
  await expect(page.locator('#ut-body .v4-code.x2.n')).toContainText('ДН');
}

test('ошибка загрузки управленческого табеля', async ({ page }) => {
  await page.route(url, r => fail(r, 'Ошибка расчёта'));
  await open(page, 'mgmt');
  await expect(page.locator('#ut-body')).toContainText('Ошибка расчёта');
});

for (const [button, action, text] of [['close', 'close', 'Период закрыт у всех: 1'], ['recalc', 'recalculate', 'Пересчитано у всех: 1']]) {
  test('отказ и повтор операции «' + action + '» для выбранного периода', async ({ page }) => {
    await period(page);
    const path = '**/api/mgmt/' + action;
    await page.route(path, r => r.fulfill({ json: { ok: true, done: [742], skipped_closed: 0 } }));
    await page.route(path, r => fail(r, 'Отказ операции'), { times: 1 });
    for (const msg of ['Отказ операции', text]) {
      await click(page, '#ut-' + button);
      const [req] = await Promise.all([page.waitForRequest(path), click(page, '[data-yes]')]);
      expect(req.postDataJSON()).toMatchObject({ year: 2026, month: 11 });
      await toast(page, msg);
    }
  });
}

test('из списка проблем открываются детали сотрудника с переносами и трассой', async ({ page }) => {
  await period(page);
  await page.route('**/api/mgmt/close', r => r.fulfill({ json: {
    ok: false, stage: 'check', total: 1, done: [], errors: [{ employee_id: 742, name: 'Иванов', error: 'Проверка не пройдена' }],
  } }));
  await click(page, '#ut-close');
  await click(page, '[data-yes]');
  await expect(page.locator('#modal')).toContainText('Проверка не пройдена');
  const detail = '**/api/mgmt?*employee_id=742&detail=true';
  await page.route(detail, r => fail(r, 'Нет деталей'), { times: 1 });
  await click(page, '#modal tr[data-emp="742"]');
  await toast(page, 'Нет деталей');
  await click(page, '#ut-body tr[data-emp="742"] button');
  const modal = page.locator('#modal');
  for (const message of ['Иванов Иван', 'Дни вне трудоустройства', 'ДН 1', 'погашено 1', 'Проверить остаток банка']) {
    await expect(modal).toContainText(message);
  }
  await expect(modal.locator('.v4-flagtext')).toContainText('После начала смены');
  await modal.locator('summary').click();
  await expect(modal.locator('.audit-item')).toContainText('Шаг проверки');
});

test('выгрузка Excel содержит период управленческого табеля', async ({ page }) => {
  await period(page);
  await page.route('**/api/mgmt/xlsx?*', r => fail(r, 'Ошибка Excel'));
  const [req] = await Promise.all([page.waitForRequest('**/api/mgmt/xlsx?*'), click(page, '#ut-xlsx')]);
  expect(req.url()).toContain('year=2026&month=11');
  await toast(page, 'Ошибка Excel');
});

test('стрелки внутри полумесяцев сохраняют год и месяц', async ({ page }) => {
  const data = await (await page.request.get('/api/mgmt?year=2026&month=11')).json();
  await page.route(url, r => {
    const half = Number(new URL(r.request().url()).searchParams.get('half')) || 1;
    const period = half === 1 ? { start: '2026-11-01', end: '2026-11-15' } : { start: '2026-11-16', end: '2026-11-30' };
    return r.fulfill({ json: { ...data, granularity: 'half_month', half, period } });
  });
  await page.evaluate(() => { Object.assign(window.state, { year: 2026, month: 11, mgmtHalf: 1 }); });
  await open(page, 'mgmt');
  await expect(page.locator('#ut-body table')).toBeVisible();
  for (const [id, half] of [['next', '2'], ['prev', '1']]) {
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#ut-' + id)]);
    expect(Object.fromEntries(new URL(req.url()).searchParams)).toMatchObject({ year: '2026', month: '11', half });
    await expect(page.locator('#ut-body table')).toBeVisible();
  }
});
