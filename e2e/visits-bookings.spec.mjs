import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, tab, toast } from './visits.mjs';

test.beforeEach(async ({ page }) => { await prepare(page); await open(page); });
const hold = { id: 911, version: 3, unit_id: 1, unit: '101', start: '2026-12-01', end: '2026-12-04',
  reason: 'Ремонт', created_at: '2026-11-25T12:00:00', start_half: 'PM', end_half: 'AM' };

test('фильтры выгрузки совпадают со списком броней, отказ догрузки не закрывает список', async ({ page }) => {
  const url = '**/api/stays/bookings?*';
  await page.route(url, r => r.request().url().includes('offset=1') ? fail(r, 'Ошибка продолжения') :
    r.fulfill({ json: { total: 2, rows: [{ id: 8, number: 'К-8', check_in: hold.start, check_out: hold.end,
      main_guest: 'Серов', created_at: hold.created_at, nights: 3 }] } }));
  await tab(page, 'bookings');
  await click(page, '[data-bk-dd=status] summary');
  const status = page.locator('[data-bk-status]').first();
  const code = await status.getAttribute('data-bk-status');
  await Promise.all([page.waitForResponse(url), status.check()]);
  await click(page, '[data-bk-dd=status] summary');
  await Promise.all([page.waitForResponse(url), click(page, '#bk-unassigned')]);
  await Promise.all([page.waitForResponse(url), click(page, '#bk-warn')]);
  await click(page, '#bk-more');
  await toast(page, 'Ошибка продолжения');
  await expect(page.locator('#bk-more')).toBeEnabled();
  const exportUrl = '**/api/stays/bookings/export?*';
  await page.route(exportUrl, r => fail(r, 'Выгрузка недоступна'));
  const [req] = await Promise.all([page.waitForRequest(exportUrl), click(page, '#bk-xlsx')]);
  expect(Object.fromEntries(new URL(req.url()).searchParams)).toMatchObject({ statuses: code, unassigned: '1', with_warnings: '1' });
  await toast(page, 'Выгрузка недоступна');
});

test('вкладка OOO повторяет загрузку, сохраняет страницу и блокирует удаление без предпросмотра', async ({ page }) => {
  const url = '**/api/stays/ooo?*';
  let refused = false;
  await page.route(url, r => {
    const more = r.request().url().includes('offset=1');
    if (more && !refused) { refused = true; return fail(r, 'Ошибка продолжения'); }
    return r.fulfill({ json: { rows: [more ? { ...hold, id: 912, reason: 'Мойка' } : hold], total: 2 } });
  });
  await page.route(url, r => fail(r, 'Ошибка OOO'), { times: 1 });
  await tab(page, 'ooo');
  await expect(page.locator('#oo-result')).toContainText('Ошибка OOO');
  await tab(page, 'bookings');
  await expect(page.locator('#bk-total')).toBeVisible();
  await tab(page, 'ooo');
  await click(page, '#oo-more');
  await toast(page, 'Ошибка продолжения');
  await click(page, '#oo-more');
  await expect(page.locator('#oo-result')).toContainText('Мойка');
  await page.locator('[data-oo-row="911"]').press('Enter');
  await page.route('**/api/stays/ooo/911?*', r => fail(r, 'Отказ проверки'));
  await click(page, '#hf-delete');
  await toast(page, 'Отказ проверки');
  const save = page.locator('#modal [data-save]');
  await expect(save).toBeDisabled();
  await expect(save).not.toHaveText('Удалить');
  await page.route('**/api/stays/ooo/911?*', r => r.fulfill({ json: { diff: {}, overbook_refused: null } }));
  await click(page, '#hf-delete');
  await expect(save).toHaveText('Удалить');
  await page.locator('#hf-title').fill('Продление ремонта');
  await expect(save).not.toHaveText('Удалить');
  await expect(save).toBeEnabled();
});

test('открытие OOO по номеру сообщает об отсутствующей записи', async ({ page }) => {
  await page.route('**/api/stays/ooo?limit=200', r => r.fulfill({ json: { rows: [hold], total: 1 } }));
  const result = await page.evaluate(async () => {
    const { openOooForm } = await import('/static/js/modules/stays_ooo.js');
    try { await openOooForm(912); } catch (e) { return e.message; }
  });
  expect(result).toContain('OOO не найден');
  await page.evaluate(async () => (await import('/static/js/modules/stays_ooo.js')).openOooForm(911));
  await expect(page.locator('#hf-title')).toHaveValue('Ремонт');
});

test('ответ старой страницы броней с ошибкой не сбрасывает новые фильтры', async ({ page }) => {
  const gate = Promise.withResolvers();
  const url = '**/api/stays/bookings?*';
  const more = r => r.url().includes('/bookings?') && r.url().includes('offset=1');
  await page.route(url, async r => {
    if (more(r.request())) { await gate.promise; return fail(r, 'Устаревшая страница'); }
    const filtered = r.request().url().includes('unassigned=1');
    return r.fulfill({ json: { total: filtered ? 1 : 2, rows: [{ id: 8, number: filtered ? 'После' : 'До',
      check_in: hold.start, check_out: hold.end, created_at: hold.created_at }] } });
  });
  await tab(page, 'bookings');
  try {
    await Promise.all([page.waitForRequest(more), click(page, '#bk-more')]);
    await click(page, '#bk-unassigned');
    await expect(page.locator('#bk-result')).toContainText('После');
  } finally {
    const done = page.waitForResponse(more);
    gate.resolve();
    await (await done).finished();
  }
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator('#bk-result')).toContainText('После');
});

test('после ошибки начальной загрузки броней фильтры позволяют повторить запрос', async ({ page }) => {
  const url = '**/api/stays/bookings?*';
  await page.route(url, r => r.fulfill({ json: { rows: [], total: 0 } }));
  await page.route(url, r => fail(r, 'Список временно недоступен'), { times: 1 });
  await tab(page, 'bookings');
  await expect(page.locator('#bk-result')).toContainText('Список временно недоступен');
  await click(page, '#bk-unassigned');
  await expect(page.locator('#bk-total')).toBeVisible();
  await expect(page.locator('#bk-result')).not.toContainText('Список временно недоступен');
});

for (const action of ['#hf-delete', '#rf-preview']) {
  test('поздний ответ проверки OOO не затрагивает другую форму ' + action, async ({ page }) => {
    const gate = Promise.withResolvers();
    await page.route('**/api/stays/ooo?*', r => r.fulfill({ json: { rows: [hold], total: 1 } }));
    const url = '**/api/stays/ooo/911?*';
    await page.route(url, async r => {
      await gate.promise;
      await r.fulfill({ json: { diff: {} } });
    });
    await tab(page, 'ooo');
    const row = page.locator('[data-oo-row="911"]');
    await row.press('Enter');
    const done = page.waitForResponse(url);
    try {
      await Promise.all([page.waitForRequest(url), click(page, action)]);
      await expect(page.locator('#hf-delete').locator('xpath=ancestor-or-self::*[@inert]')).toHaveCount(1);
      await page.keyboard.press('Escape');
      await row.press('Enter');
      await page.locator('#hf-title').fill('Другая проверка', { timeout: 2000 });
    } finally { gate.resolve(); }
    await (await done).finished();
    await expect(page.locator('#rf-preview-out')).toBeEmpty();
    await expect(page.locator('#modal [data-save]')).not.toHaveText('Удалить');
  });
}
