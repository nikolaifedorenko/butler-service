import { expect, test } from './fixtures.mjs';
import { open, prepare, tab } from './visits.mjs';

test.use({ serviceWorkers: 'block' });

const day = '2026-12-09';

async function openCard(page, button, key) {
  await expect(button).toBeVisible();
  await expect(button).toHaveRole('button', { timeout: 5000 });
  await button.press('ArrowLeft');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await button.press(key);
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(button).toBeFocused();
}

test.beforeEach(async ({ page }) => {
  await prepare(page);
  await open(page);
  await expect(page.locator('#stays-body button[data-bar]').first()).toBeVisible();
});

test('Табло дня · заезд, незаезд и вывод из фонда доступны по клавиатуре только для активных строк', async ({ page }) => {
  const id = Number(await page.locator('#stays-body button[data-bar]').first().getAttribute('data-bar'));
  const otherId = await page.locator('#stays-body button[data-bar]').evaluateAll(
    (bars, first) => bars.map(bar => Number(bar.dataset.bar)).find(value => value !== first), id);
  expect(otherId).toBeGreaterThan(0);
  const row = { reservation_id: id, unit: '102', guests: [{ name: 'Иванов' }], guests_count: 1, cover_status: 'uncovered' };
  const ooo = { kind: 'ooo', id: 111, events: ['starts'], unit: '103', start: day, end: day,
    start_half: 'AM', end_half: 'PM', title: 'Ремонт' };
  let visibility = 'full';
  await page.route('**/api/stays/day?*', r => r.fulfill({ json: {
    visibility, date: day, arrivals: [row], departures: [], attention: [ooo],
    in_house: [], no_show: [{ reservation_id: otherId }], totals: {},
  } }));
  await tab(page, 'day');
  const rows = page.locator('[data-db-row]');
  await openCard(page, rows.first(), 'Enter');
  await openCard(page, rows.last(), 'Space');
  await page.locator('[data-dtab=attention]').press('Enter');
  await openCard(page, page.locator('[data-db-ooo]'), 'Space');
  visibility = 'occupancy';
  await page.locator('[data-dtab=arrivals]').press('Enter');
  await expect(rows.last()).toHaveText('бронь');
  await expect(page.locator('[data-db-row][tabindex], [data-db-row][role=button]')).toHaveCount(0);
  await page.locator('[data-dtab=attention]').press('Enter');
  await expect(page.locator('[data-db-ooo]')).toHaveJSProperty('tabIndex', -1);
});

test('Мои гости · открытие брони в месяце и возврат к той же полосе', async ({ page }) => {
  const id = Number(await page.locator('#stays-body button[data-bar]').first().getAttribute('data-bar'));
  const base = await page.evaluate(async date => (await import('/static/js/modules/stays.js')).staysPos(date, 0), day);
  await page.route('**/api/stays/mine/month?*', r => r.fulfill({ json: {
    days: [day], limit: 2, absences: [], load: [],
    rows: [{ unit_id: 102, label: '102', bars: [
      { reservation_id: id, start_pos: base, end_pos: base + 1, main_guest: 'Иванов' },
    ] }],
  } }));
  await open(page, 'mystays');
  await page.locator('[data-mtab=month]').press('Enter');
  await openCard(page, page.locator('.mm-bar'), 'Enter');
});

test('Батлеры · одна остановка Tab, стрелки по дням и сотрудникам, границы и возврат из карточки', async ({ page }) => {
  const days = [day, '2026-12-10'];
  const rows = ['Иванов', 'Петров'].map((name, i) => ({
    name, employee_id: i + 1, escort: true,
    cells: days.map(day => ({ day, duty: 'shift', load: 0, units: [], guests: [], warnings: [] })),
  }));
  await page.route('**/api/stays/board/butlers?*', r => r.fulfill({ json: { days, rows, limit: 4 } }));
  await tab(page, 'butlers');
  const grid = page.locator('.bb-grid');
  const cells = grid.getByRole('button');
  await expect(grid.locator('.bb-cell')).toHaveCount(4);
  await expect(cells).toHaveCount(4, { timeout: 5000 });
  await expect(grid).toHaveJSProperty('tabIndex', -1);
  await page.locator('#sm-today').focus();
  await page.keyboard.press('Tab');
  await expect(cells.first()).toBeFocused();
  for (const [key, index] of [
    ['ArrowUp', 0], ['ArrowLeft', 0], ['ArrowRight', 1], ['ArrowDown', 3],
    ['ArrowDown', 3], ['ArrowRight', 3], ['ArrowLeft', 2], ['ArrowUp', 0], ['ArrowDown', 2],
  ]) {
    await page.keyboard.press(key);
    await expect(cells.nth(index)).toBeFocused();
    await expect(grid.locator('[tabindex="0"]')).toHaveCount(1);
  }
  await expect(cells.nth(2)).toHaveAccessibleName(/Петров.*09\.12/);
  await page.keyboard.press('Space');
  await expect(page.getByRole('dialog', { name: /Петров.*09\.12/ })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(cells.nth(2)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(grid.locator(':focus')).toHaveCount(0);
  await page.route('**/api/stays/board/butlers?*', r => r.fulfill({ json: { days, rows: [], limit: 4 } }));
  await page.locator('#sm-next').press('Enter');
  await expect(grid.locator('.empty')).toBeVisible();
  await expect(grid).toHaveJSProperty('tabIndex', 0);
});
