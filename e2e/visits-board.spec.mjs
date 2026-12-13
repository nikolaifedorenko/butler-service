import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, tab, toast } from './visits.mjs';

test.beforeEach(async ({ page }) => prepare(page));
const unit = { reservation_id: 877, label: 'Вилла', unit: 'Вилла', guests: [{ name: 'Орлов' }], cover_status: 'replacement' };
const day = '2026-12-09';

test('ошибка загрузки вкладки позволяет повторить запрос с клавиатуры', async ({ page }) => {
  await open(page);
  await page.route('**/api/stays/board/butlers?*', r => fail(r, 'Нет данных'), { times: 1 });
  await tab(page, 'butlers');
  const view = page.locator('#view-stays');
  await view.getByRole('button', { name: 'Повторить' }).press('Enter');
  await expect(view.locator('.bb-grid')).toBeVisible();
  await expect(view.locator('[data-stab=butlers]')).toBeFocused();
});

test('замена батлера сохраняет выбранные бронь и день после отказа', async ({ page }) => {
  const board = { limit: 4, days: [day], rows: [{ name: 'Батлер', escort: true, employee_id: 804, cells: [
    { duty: 'off', day, guests: ['Орлов'], warnings: ['need_replacement', 'off_shift'], units: [unit], load: 1 },
  ] }] };
  await page.route('**/api/stays/board/butlers?*', r => r.fulfill({ json: board }));
  await page.route('**/api/stays/day?*', r => r.fulfill({ json: { in_house: [unit] } }));
  await page.route('**/api/stays/coverage/add-shift', r => fail(r, 'Смена недоступна'));
  await page.route('**/api/stays/coverage/candidates?*', r => r.fulfill({ json: [
    { name: 'Иванов', employee_id: 805, knows_guest: true, load_after: 2, note: 'Свободен' },
  ] }));
  const url = '**/api/stays/coverage/day';
  await page.route(url, r => r.fulfill({ json: { ok: true } }));
  await page.route(url, r => fail(r, 'Ошибка назначения'), { times: 2 });
  await open(page);
  await tab(page, 'butlers');
  const cell = '[data-bb-emp="804"]';
  await click(page, cell);
  await click(page, '#bb-add-shift');
  await toast(page, 'Смена недоступна');
  await click(page, '#bb-assign');
  await click(page, '#bb-assign-save');
  await toast(page, 'Ошибка назначения');
  await click(page, '[data-replace-res="877"]');
  await expect(page.locator('#modal')).toContainText('знает гостя');
  await click(page, '#modal [data-close]');
  await click(page, cell);
  await click(page, '[data-replace-res="877"]');
  for (const text of ['Ошибка назначения', 'Батлер заменён']) {
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-pick="805"]')]);
    expect(req.postDataJSON()).toEqual({ reservation_id: 877, employee_id: 805, day });
    await toast(page, text);
  }
});

test('табло показывает потребность в замене и дату следующего дня', async ({ page }) => {
  await page.route('**/api/stays/day?*', r => {
    const date = new URL(r.request().url()).searchParams.get('date') || day;
    return r.fulfill({ json: { date, arrivals: [unit], departures: [], in_house: [], attention: [], no_show: [], totals: {} } });
  });
  await open(page);
  await tab(page, 'day');
  await expect(page.locator('[data-db-row="877"]')).toContainText('нужна подмена');
  await page.locator('#db-date').fill(day);
  await click(page, '#db-next');
  await expect(page.locator('#db-date')).toHaveValue('2026-12-10');
});
