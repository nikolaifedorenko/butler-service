import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('батлер видит закрепления и главного гостя, сохраняет сопровождающего', async ({ page, browser, baseURL }) => {
  test.setTimeout(90_000);
  const manager = await browser.newContext({ baseURL });
  let reservation;
  try {
    const admin = await manager.newPage();
    // Каждый вход сдвигает общие тестовые часы одноразовых кодов.
    await login(page, 'ivanov');
    await login(admin, 'admin');
    const employeeId = await page.evaluate(async () => {
      const { api } = await import('/static/js/core.js');
      return (await api('/api/auth/me')).user.employee_id;
    });
    reservation = await admin.evaluate(async employeeId => {
      const { api, todayISO } = await import('/static/js/core.js');
      const { staysAddDays, staysFund } = await import('/static/js/modules/stays.js');
      const fund = await staysFund();
      const category = fund.categories.find(cat => fund.units.filter(u => u.category_id === cat.id && u.active).length >= 2);
      const units = fund.units.filter(unit => unit.category_id === category.id && unit.active).slice(0, 2);
      const [check_in, move_date, check_out] = [65, 66, 67].map(offset => staysAddDays(todayISO(), offset));
      const guest = await api('/api/stays/guests', { method: 'POST', body: { last_name: 'ПроверкаСопровождения' } });
      const { result } = await api('/api/stays/reservations', { method: 'POST', body: {
        number: `ЛИЧНАЯ-${Date.now()}`, category_id: category.id, check_in, check_out,
        moves: [{ move_date, category_id: category.id }],
        pins: { 0: units[0].id, 1: units[1].id },
        occupants: [{ guest_id: guest.id, role: 'main', date_from: check_in, date_to: check_out }],
      } });
      await api('/api/stays/coverage/day', { method: 'PUT', body: {
        day: check_in, reservation_id: result.id, employee_id: employeeId,
      } });
      const unitLabels = result.segments.map(segment =>
        fund.units.find(unit => unit.id === segment.unit_id)?.label || `Объект #${segment.unit_id}`);
      return { ...result, unitLabels, categoryCode: category.code };
    }, employeeId);
  } finally {
    await manager.close();
  }

  expect(reservation.segments).toHaveLength(2);
  expect(reservation.segments.every(segment => segment.pinned && segment.unit_id != null)).toBe(true);

  await page.evaluate(async ({ check_in }) => {
    const { state } = await import('/static/js/core.js');
    const { mineState } = await import('/static/js/modules/stays_mine.js');
    [state.year, state.month] = check_in.split('-').slice(0, 2).map(Number);
    mineState.tab = 'month';
    window.navigate('mystays');
  }, reservation);
  await page.locator(`#view-mystays [data-bar="${reservation.id}"]`).first().click();
  const dialog = page.getByRole('dialog', { name: `Бронь ${reservation.number}` });
  await dialog.getByRole('button', { name: 'Изменить', exact: true }).click();
  await expect(dialog.locator('#rf-note')).toBeEditable();

  const moves = dialog.locator('#rf-moves');
  const pins = dialog.locator('#rf-pins');
  const main = dialog.locator('#rf-occupants .sb-line').filter({ hasText: 'ПроверкаСопровождения' });
  await expect(moves.locator('input:enabled, select:enabled, button:enabled')).toHaveCount(0);
  await expect(moves).toContainText(reservation.categoryCode);
  await expect(pins.locator('input:enabled, select:enabled, button:enabled')).toHaveCount(0);
  const segmentRows = pins.locator('.sb-line');
  await expect(segmentRows).toHaveCount(reservation.segments.length);
  for (const [i, label] of reservation.unitLabels.entries()) {
    await expect(segmentRows.nth(i)).toContainText(label);
    await expect(segmentRows.nth(i)).toContainText('закреплён');
  }
  await expect(main).toContainText('главный');
  await expect(main.locator('input:enabled, select:enabled, button:enabled')).toHaveCount(0);

  await dialog.locator('#rf-comp-add').click();
  await dialog.locator('[data-cp-kind]').selectOption('driver');
  await dialog.locator('[data-cp-desc]').fill('Водитель встречает у входа');
  const written = page.waitForResponse(r => r.request().method() === 'PUT'
    && new URL(r.url()).pathname === `/api/stays/reservations/${reservation.id}`);
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click();
  const response = await written;
  expect(response.ok(), await response.text()).toBe(true);
  await expect(dialog).toBeHidden();

  await page.reload();
  await expect(page.locator('#view-today.active')).toBeVisible();
  const saved = await page.evaluate(async id => {
    const { api } = await import('/static/js/core.js');
    return api(`/api/stays/reservations/${id}`);
  }, reservation.id);
  expect(saved.companions).toEqual([{ kind: 'driver', description: 'Водитель встречает у входа' }]);
  expect(saved.moves).toEqual(reservation.moves);
  expect(saved.segments).toEqual(reservation.segments);
  expect(saved.occupants).toEqual(reservation.occupants);
});
