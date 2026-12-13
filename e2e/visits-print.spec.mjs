import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './visits.mjs';

const url = '**/api/stays/board/units/export?*';
test.beforeEach(async ({ page }) => {
  await prepare(page);
  await open(page);
  await expect(page.locator('#view-stays .sb-grid')).toBeVisible();
  await click(page, '.sb-exports summary');
});
async function pdf(page) {
  await page.route(url, async r => {
    const marker = (await page.context().cookies()).find(c => c.name === 'tt_auth_context').value;
    await r.fulfill({ contentType: 'application/pdf', body: '%PDF-1.7', headers: { 'X-Butler-Auth-Context': marker } });
  });
}

test('при блокировке всплывающего окна PDF скачивается', async ({ page }) => {
  await pdf(page);
  await page.evaluate(() => { window.open = () => null; });
  const [file] = await Promise.all([page.waitForEvent('download'), click(page, '#sb-print')]);
  expect(file.suggestedFilename()).toMatch(/^shakhmatka_\d{4}-\d{2}\.pdf$/);
  expect(await file.failure()).toBeNull();
  await toast(page, 'PDF скачан');
});

test('ошибка PDF закрывает окно и сообщает код ответа', async ({ page }) => {
  await page.route(url, r => fail(r, 'Сбой печати', 503));
  await click(page, '#sb-print');
  await toast(page, 'Не удалось открыть PDF шахматки (503)');
  await expect.poll(() => page.context().pages().length).toBe(1);
});

test('при возврате во вкладку ошибка проверки сессии закрывает предпросмотр', async ({ page }) => {
  await pdf(page);
  await page.evaluate(() => {
    window.open = () => (window.preview = { closed: false, close() { this.closed = true; },
      location: { replace() { window.previewReady = true; } } });
  });
  await click(page, '#sb-print');
  await expect.poll(() => page.evaluate(() => window.previewReady)).toBe(true);
  await page.route('**/api/auth/context', r => r.abort());
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect.poll(() => page.evaluate(() => window.preview.closed)).toBe(true);
});

test('устаревшая сессия не делает запрос печати', async ({ page }) => {
  const reads = [];
  await page.route(url, r => { reads.push(r.request().method()); return fail(r, 'Нет сессии'); });
  await page.evaluate(async () => {
    const { adoptAuthContext } = await import('/static/js/core.js');
    const { previewStaysPdf } = await import('/static/js/modules/stays_print.js');
    adoptAuthContext(null);
    await previewStaysPdf('/api/stays/board/units/export?format=pdf', 'board.pdf', () => true);
  });
  await toast(page, 'Сессия изменилась');
  expect(reads).toEqual([]);
});

test('анонимная сводка запрашивается с выбранным периодом', async ({ page }) => {
  const path = '**/api/stays/export?*';
  await page.route(path, r => fail(r, 'Ошибка сводки'));
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '#sb-xlsx-anon')]);
  const params = new URL(req.url()).searchParams;
  expect(params.get('kind')).toBe('anon');
  expect(params.get('first')).toMatch(/-01$/);
  expect(params.get('last')).toMatch(/-(28|29|30|31)$/);
  await toast(page, 'Ошибка сводки');
});
