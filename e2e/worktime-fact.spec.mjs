import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare } from './worktime.mjs';

test('факт показывает ошибки каждого слоя и предлагает своего сотрудника без справочника', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.route('**/api/fact/month?*', r => fail(r, 'Ошибка месяца'));
  await page.route('**/api/fact/day?*', r => fail(r, 'Ошибка дня'));
  await page.route('**/api/fact/sessions?*', r => fail(r, 'Ошибка истории'));
  await open(page, 'fact');
  await expect(page.locator('#fm-body')).toContainText('Ошибка месяца');
  await click(page, '#fc-mode [data-mode=numbers]');
  await expect(page.locator('#fd-body')).toContainText('Ошибка дня');
  await page.route('**/api/employees', r => fail(r, 'Нет списка'));
  const own = await page.evaluate(() => {
    const state = window.state;
    state.employees = [];
    return state.user.employee_id;
  });
  const [req] = await Promise.all([page.waitForRequest('**/api/fact/sessions?*'), click(page, '#fc-mode [data-mode=sessions]')]);
  expect(new URL(req.url()).searchParams.get('employee_id')).toBe(String(own));
  await expect(page.locator('#fc-emp')).toHaveValue(String(own));
  await expect(page.locator('#fc-body')).toContainText('Ошибка истории');
});

test('день различает коды, переработку в банк и дату вне трудоустройства', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/fact/day?*', async r => {
    const data = await (await r.fetch()).json();
    const card = { plan_minutes: 480, work_minutes: 480, fact_minutes: 540, overtime_minutes: 60,
      timesheet_value: 'Я 8', flags: [], pays_overtime: false };
    data.rows = data.rows.slice(0, 4).map((row, i) => ({ ...row, out_of_staff: i === 2,
      card: i === 2 ? null : i === 3 ? { ...card, fact_minutes: 480, overtime_minutes: 0,
        flags: [{ code: 'late', title: 'Опоздание' }] } : { ...card, codes: i ? {} : { ДН: 60 } } }));
    await r.fulfill({ json: data });
  });
  await open(page, 'fact');
  await click(page, '#fc-mode [data-mode=numbers]');
  const day = page.locator('#fd-date');
  const today = await day.inputValue();
  await expect(page.locator('#fd-body .v4-code.n')).toContainText('ДН 1');
  await expect(page.locator('#fd-body')).toContainText('в банк');
  await expect(page.locator('#fd-body')).toContainText('не в штате в этот день');
  await expect(page.locator('#fd-body .v4-flagtext')).toHaveText(/Опоздание/);
  await day.fill('2026-11-15');
  await expect(page.locator('#fd-body .v4-flagtext')).toBeVisible();
  await click(page, '#fd-prev');
  await expect(day).not.toHaveValue(today);
  await click(page, '#fd-today');
  await expect(day).toHaveValue(today);
  await expect(page.locator('#fd-body .v4-code.n')).toContainText('ДН 1');
  await page.unrouteAll({ behavior: 'wait' });
});
