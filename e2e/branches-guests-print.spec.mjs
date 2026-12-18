import { expect, test } from './fixtures.mjs';
import { prepare } from './visits.mjs';

const path = '**/api/stays/board/units/export?*';
const session = '**/api/auth/context';
test.beforeEach(async ({ page }) => {
  await prepare(page);
  const marker = (await page.context().cookies()).find(c => c.name === 'tt_auth_context').value;
  await page.route(path, r => r.fulfill({
    contentType: 'application/pdf', body: '%PDF-1.7', headers: { 'X-Butler-Auth-Context': marker },
  }));
  await page.evaluate(() => {
    window.open = () => (window.preview = {
      closed: false, close() { this.closed = true; },
      location: { replace() { window.displayed = true; } },
    });
  });
});

const preview = page => page.evaluate(async () => {
  const { previewStaysPdf } = await import('/static/js/modules/stays_print.js');
  await previewStaysPdf('/api/stays/board/units/export?format=pdf', 'board.pdf', () => !window.leftBoard);
});
const closed = async page => {
  expect(await page.evaluate(() => window.preview.closed)).toBe(true);
  expect(await page.evaluate(() => window.displayed)).toBeFalsy();
};

test('истекшая сессия закрывает окно печати', async ({ page }) => {
  await page.route(session, r => r.fulfill({ status: 401 }));
  await page.route(path, r => r.fulfill({ status: 401 }));
  await preview(page);
  await closed(page);
  await expect(page.locator('#login-screen')).toBeVisible();
});

test('PDF чужого контекста и неподтверждённой сессии не попадает в предпросмотр', async ({ page }) => {
  await page.route(path, r => r.fulfill({ headers: { 'X-Butler-Auth-Context': 'another' }, body: '%PDF' }), { times: 1 });
  await preview(page);
  await closed(page);
  await page.route(session, r => r.fulfill({ status: 503 }));
  await preview(page);
  await closed(page);
});

test('уход с шахматки отменяет печать и сообщения об ошибке запроса', async ({ page }) => {
  await page.evaluate(() => { window.leftBoard = true; });
  await preview(page);
  await closed(page);
  await page.route(path, r => r.abort('failed'));
  await preview(page);
  await closed(page);
  await expect(page.locator('#toast-host')).toBeEmpty();
});

test('несколько событий возврата к окну печати разделяют одну проверку сессии', async ({ page }) => {
  await preview(page);
  expect(await page.evaluate(() => window.displayed)).toBe(true);
  const gate = Promise.withResolvers();
  let reads = 0;
  const validation = page.waitForResponse(session);
  await page.route(session, async r => {
    reads++;
    await gate.promise;
    await r.continue();
  });
  try {
    await Promise.all([page.waitForRequest(session), page.evaluate(() => {
      Object.defineProperty(document, 'hidden', { value: true, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
      delete document.hidden;
      window.dispatchEvent(new Event('focus'));
      window.dispatchEvent(new Event('pageshow'));
      document.dispatchEvent(new Event('visibilitychange'));
    })]);
  } finally { gate.resolve(); }
  await (await validation).finished();
  expect(reads).toBe(1);
  // Повторная проверка начнётся только после завершения первой. Если первая
  // отклонила сессию, обработчик уже снят и повторный запрос не состоится.
  await expect.poll(async () => {
    if (reads < 2) await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    return reads;
  }).toBe(2);
  expect(await page.evaluate(() => window.preview.closed)).toBe(false);
  await page.evaluate(() => {
    window.preview.close();
    window.dispatchEvent(new Event('focus'));
  });
});

test('печать по дням отсекает записи вне месяца и отмечает периоды вне фильтра', async ({ page }) => {
  const url = '**/api/docs/print';
  await page.route(url, r => r.fulfill({ status: 200, body: '' }));
  const [request] = await Promise.all([page.waitForRequest(url), page.evaluate(async () => {
    const { staysPos, staysEmptyFilters } = await import('/static/js/modules/stays.js');
    const { printStaysBoard } = await import('/static/js/modules/stays_print.js');
    const days = ['2026-11-01', '2026-11-02'];
    const base = staysPos(days[0], 0);
    const unit = { unit_id: 1, label: '101', labels: [], categories: [], off: [[days[0], days[0], 'filtered']] };
    const bars = [{ unit_id: 1, start_pos: base + 2, end_pos: base + 3, guests_count: 1 }];
    const holds = [{ unit_id: 1, start_pos: base - 6, end_pos: base - 1, title: 'Прошлый ремонт' },
      { unit_id: 1, start_pos: base + 4, end_pos: base + 7, title: 'Следующий ремонт' }];
    const absent = { ...unit, unit_id: 2, label: '102', off: [[days[0], days[1], 'absent']] };
    await printStaysBoard({ days, units: [unit, absent], holds, blocks: [], bars }, { categories: [] },
      { ...staysEmptyFilters(), escorted: true }, 'names', 'Ноябрь');
  })]);
  const { body } = request.postDataJSON();
  for (const value of ['с сопровождением', 'Вне фильтра', 'Нет в фонде', 'Занято']) expect(body).toContain(value);
  expect(body).not.toContain('ремонт');
});

test('проверка сессии после открытия PDF закрывает предпросмотр при потере подтверждения', async ({ page }) => {
  await preview(page);
  expect(await page.evaluate(() => window.displayed)).toBe(true);
  await page.route(session, r => r.fulfill({ status: 503 }));
  await Promise.all([page.waitForResponse(session), page.evaluate(() => window.dispatchEvent(new Event('focus')))]);
  await expect.poll(() => page.evaluate(() => window.preview.closed)).toBe(true);
});
