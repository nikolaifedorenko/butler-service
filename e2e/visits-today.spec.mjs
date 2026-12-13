import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { click, fail, toast } from './visits.mjs';

test('Сегодня сохраняет фокус в списке при исчезновении брони после ошибки открытия', async ({ page }) => {
  const date = '2026-11-26';
  let reservations = [{ reservation_id: 1, check_in: date, check_out: '2026-11-28', departing: false, unit: '101', guests: [] }];
  await page.route('**/api/stays/mine/today', r => r.fulfill({ json: { date, reservations } }));
  await page.route('**/api/punches/status', r => r.fulfill({ json: { on_shift: false, shift: null } }));
  await page.route('**/api/punches', r => fail(r, 'Ошибка отметки'));
  await page.route('**/api/presence/board', r => r.fulfill({ json: {
    at_work_now: 0, expected_now: 1, yet_to_come: [{ already_started: true, employee: { short_name: 'Серов' } }],
  } }));
  await page.route('**/api/stays/reservations/1/card', r => fail(r, 'Ошибка карточки'));
  await page.route('**/api/stays/reservations/1/history', r => r.fulfill({ json: [] }));
  await login(page, 'gromova');
  await expect(page.locator('#view-today [data-late]')).toContainText('Серов');
  await click(page, '#today-punch');
  await toast(page, 'Ошибка отметки');
  const card = page.locator('#view-today [data-reservation="1"]');
  await card.click();
  await toast(page, 'Не удалось открыть бронь');
  await card.focus();
  reservations = [];
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(page.locator('#view-today [data-today-ready="mine"]')).toBeFocused();
});
