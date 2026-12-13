import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const period = '**/api/mgmt?*';
const detail = '**/api/mgmt?*employee_id=742&detail=true';
const rowButton = '#ut-body tr[data-emp="742"] button';
test.beforeEach(async ({ page }) => prepare(page));

async function setup(page) {
  const data = await (await page.request.get('/api/mgmt?year=2026&month=11')).json();
  const day = data.days[1];
  const row = {
    employee: { id: 742, short_name: 'Никитин', full_name: 'Никитин Андрей', group: 'Смена' },
    state: { closed: true }, days: [{ day, timesheet_value: 'Я 8', plan_hours: 8, timesheet_plan_hours: 8, plan_equals_fact: true,
      fact_minutes: 540, work_minutes: 480, overtime_minutes: 60, pays_overtime: false, codes: { ДЯ: 60 } }],
    ut: { [day]: { ДЯ: 60 } }, totals: { ДЯ: 60 },
    bank: { open: 12, open_normalized: 0, open_h: 0.2, paid: 0, closed: -30, closed_h: -0.5, adjustments_h: 0, credited_h: 0 },
    debt: { total_h: 1, residual_h: 0.5 }, deferred: [],
    cuts: [{ tariff: 'ДЯ', source_day: day, taken_minutes: 60, paid_minutes: 60 }], exceptions: [],
  };
  Object.assign(data, { rows: [row], blocking: {}, can_close: true, can_recalculate: true });
  await page.route(period, r => r.fulfill({ json: data }));
  await page.evaluate(() => { Object.assign(window.state, { year: 2026, month: 11, mgmtHalf: null }); });
  return data;
}

test('закрытый полумесяц с отрицательным банком, удержанием и правилом План=Факт', async ({ page }) => {
  const data = await setup(page);
  Object.assign(data, { granularity: 'half_month', half: 1, period: { start: '2026-11-01', end: '2026-11-15' } });
  await open(page, 'mgmt');
  const row = page.locator('#ut-body tr[data-emp="742"]');
  for (const text of ['закрыт', '-0,5', 'ДЯ']) await expect(row).toContainText(text);
  const [req] = await Promise.all([page.waitForRequest(detail), click(page, rowButton)]);
  expect(new URL(req.url()).searchParams.get('half')).toBe('1');
  const modal = page.locator('#modal');
  for (const text of ['период закрыт', 'План=Факт', 'в банк', 'погашено 1', 'Трасса расчёта (0)']) await expect(modal).toContainText(text);
});

test('детали сотрудника различают ошибку расчёта и отсутствие данных', async ({ page }) => {
  const data = await setup(page);
  delete data.rows[0].days;
  await open(page, 'mgmt');
  for (const [payload, text] of [[{}, 'Нет данных'], [{ rows: [{ error: 'Ошибка сотрудника' }] }, 'Ошибка сотрудника']]) {
    await page.route(detail, r => r.fulfill({ json: payload }), { times: 1 });
    await click(page, rowButton);
    await toast(page, text);
    await expect(page.locator('#modal-backdrop')).toBeHidden();
  }
  await click(page, rowButton);
  await expect(page.locator('#modal')).toContainText('Никитин Андрей');
});

test('при отсутствии права закрывать период видны обе причины блокировки', async ({ page }) => {
  const data = await setup(page);
  Object.assign(data, { can_close: false, rows: [], blocking: {
    previous_period: { start: '2026-10-01', end: '2026-10-31' }, opening_bank_missing: true,
  } });
  await open(page, 'mgmt');
  await expect(page.locator('#ut-body')).toContainText('Нет сотрудников');
  await expect(page.locator('.mgmt-blocking')).toContainText('Обратитесь к руководителю');
  await expect(page.locator('.mgmt-blocking')).toContainText('не указан начальный остаток часов');
  await expect(page.locator('#ut-close')).toBeHidden();
});

test('стрелки переходят через границу года в обе стороны', async ({ page }) => {
  const data = await setup(page);
  await page.evaluate(() => { Object.assign(window.state, { year: 2026, month: 12 }); });
  await open(page, 'mgmt');
  await expect(page.locator(rowButton)).toBeVisible();
  for (const [button, year, month] of [['next', '2027', '1'], ['prev', '2026', '12']]) {
    Object.assign(data, { year: +year, month: +month });
    const [req] = await Promise.all([page.waitForRequest(period), click(page, '#ut-' + button)]);
    expect(Object.fromEntries(new URL(req.url()).searchParams)).toMatchObject({ year, month });
    await expect(page.locator(rowButton)).toBeVisible();
  }
});

test('повторное закрытие учитывает пропущенных сотрудников, проверка пересчёта показывает ошибку', async ({ page }) => {
  await setup(page);
  await open(page, 'mgmt');
  for (const [done, text] of [[[], 'Период уже закрыт у всех'], [[742], 'ещё 2 были закрыты раньше']]) {
    await page.route('**/api/mgmt/close', r => r.fulfill({ json: { ok: true, done, skipped_closed: 2 } }), { times: 1 });
    await click(page, '#ut-close');
    await click(page, '[data-yes]');
    await toast(page, text);
  }
  await page.route('**/api/mgmt/recalculate', r => r.fulfill({ json: {
    ok: false, stage: 'check', total: 1, errors: [{ employee_id: 742, name: 'Никитин', error: 'Не заполнен табель' }],
  } }));
  await click(page, '#ut-recalc');
  await click(page, '[data-yes]');
  await expect(page.locator('#modal')).toContainText('период пересчитается у всех сразу');
});

test('предыдущий период и подробности сотрудника из окна ошибок закрытия', async ({ page }) => {
  const data = await setup(page);
  data.granularity = 'half_month';
  data.half = null;
  data.blocking = { previous_period: { year: 2026, month: 10, half: 2, start: '2026-10-16', end: '2026-10-31' } };
  await page.route('**/api/mgmt/close', r => r.fulfill({ json: {
    ok: false, stage: 'check', total: 1, errors: [{ employee_id: 742, name: 'Никитин', error: 'Ошибка' }],
  } }));
  await open(page, 'mgmt');
  await expect(page.locator('.mgmt-blocking button')).toBeVisible();
  await click(page, '#ut-close');
  const [res] = await Promise.all([page.waitForResponse(period), click(page, '[data-yes]')]);
  await res.finished();
  await click(page, '#modal tr[data-emp="742"]');
  await expect(page.locator('#modal')).toContainText('Никитин Андрей');
});

test('только отсутствие начального остатка не предлагает переход к предыдущему периоду', async ({ page }) => {
  const data = await setup(page);
  data.blocking = { opening_bank_missing: true };
  await open(page, 'mgmt');
  await expect(page.locator('.mgmt-blocking')).toContainText('не указан начальный остаток часов');
  await expect(page.locator('.mgmt-blocking button')).toHaveCount(0);
});
