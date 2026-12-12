import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.beforeEach(async ({ page }) => prepare(page));

test('список для отсутствия в табеле не берётся из предыдущего графика', async ({ page }) => {
  await page.route('**/api/schedule?*', async r => {
    const data = await (await r.fetch()).json();
    data.rows = data.rows.slice(0, 1);
    await r.fulfill({ json: data });
  });
  await open(page, 'schedule');
  await expect(page.locator('#grid-host tr.emp-row').first()).toBeVisible();
  await open(page, 'timesheet');
  await expect(page.locator('#tb-body table')).toBeVisible();
  const employees = await page.locator('#tb-body td.who[data-emp]').evaluateAll(cells => cells.map(c => c.dataset.emp));
  expect(employees.length).toBeGreaterThan(1);
  await page.route('**/api/shift-types/tabel-codes', r => fail(r, 'Ошибка кодов'));
  await click(page, '#tb-absence');
  await expect(page.locator('#rg-code')).toContainText('справочник не загрузился');
  expect(await page.locator('#rg-emps input').evaluateAll(items => items.map(x => x.value))).toEqual(employees);
});

test('пустой график предлагает сотрудников из справочника и переходит к месяцу назначения', async ({ page }) => {
  await page.route('**/api/schedule?*', async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, rows: [] } });
  }, { times: 1 });
  await open(page, 'schedule');
  await expect(page.locator('#grid-host')).toContainText('Сотрудники не найдены');
  await click(page, '#btn-range');
  const emp = page.locator('#rg-emps input').first();
  await emp.check();
  const id = Number(await emp.inputValue());
  await page.locator('#rg-from').fill('2027-03-02');
  await page.locator('#rg-to').fill('2027-03-04');
  const url = '**/api/schedule/range-absence';
  await page.route(url, r => r.fulfill({ json: { ok: true, written: 2, skipped: 1, mode: 'schedule_absence' } }));
  await page.route(url, r => r.fulfill({ json: { ok: false, errors: [{ date: '2027-03-03', error: 'Конфликт' }] } }), { times: 1 });
  await page.route(url, r => fail(r, 'Отказ назначения'), { times: 1 });
  for (const msg of ['Отказ назначения', 'Ничего не назначено', 'пропущено 1']) {
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-ok]')]);
    expect(req.postDataJSON()).toMatchObject({ employee_ids: [id], first: '2027-03-02', last: '2027-03-04', code: '' });
    await toast(page, msg);
  }
  await expect(page.locator('#m-label')).toHaveText('март 2027');
});
