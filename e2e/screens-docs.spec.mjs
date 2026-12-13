import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const period = '**/api/schedule/absence-period?*';
const render = '**/api/docs/render';
const sample = { start: '2026-11-30', end: '2026-12-01', doc_type: 'time_off_request',
  partial: { from_time: '13:00', until_time: '15:30', reason: { name: 'Отлучка' } },
  intervals_text: 'с 13:00 до 15:30', notes: ['Первая', 'Вторая'], hours: 2.5 };
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });
const statement = (page, format) => page.evaluate(async fmt => {
  const docs = await import('/static/js/modules/docs.js');
  if (fmt === 'print') await docs.printAbsenceRequest(81, '2026-11-30', '', 13);
  else await docs.downloadAbsenceDoc(81, '2026-11-30', fmt, '', 13);
}, format);

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
  await page.route(period, route => route.fulfill({ json: sample }));
});

test('заявление DOCX включает период целиком, время, причину и примечания', async ({ page }) => {
  await page.route(render, route => route.fulfill({ body: 'DOCX', headers: { 'Content-Disposition': 'attachment; filename="request.docx"' } }));
  const [query, request, download] = await Promise.all([
    page.waitForRequest(period), page.waitForRequest(render), page.waitForEvent('download'), statement(page, 'docx'),
  ]);
  expect(new URL(query.url()).searchParams.get('absence_id')).toBe('13');
  expect(request.postDataJSON()).toMatchObject({ employee_id: 81, format: 'docx', type: 'time_off_request',
    date_from: sample.start, date_to: sample.end, from_time: '13:00', until_time: '15:30', hours: 2.5,
    intervals: sample.intervals_text, reason: 'Отлучка', note: 'Первая; Вторая' });
  expect(download.suggestedFilename()).toBe('request.docx');
  await toast(page, 'Документ DOCX скачан');
});

test('при блокировке вкладки PDF скачивается без лишнего адреса файла в памяти', async ({ page }) => {
  await page.route(render, r => r.fulfill({ contentType: 'application/pdf', body: '%PDF-1.7' }));
  await page.evaluate(() => {
    window.open = () => null;
    const create = URL.createObjectURL.bind(URL);
    const revoke = URL.revokeObjectURL.bind(URL);
    const active = window.pdfAddresses = new Set();
    URL.createObjectURL = blob => {
      const url = create(blob);
      if (blob.type === 'application/pdf') active.add(url);
      return url;
    };
    URL.revokeObjectURL = url => { active.delete(url); revoke(url); };
  });
  const [download] = await Promise.all([page.waitForEvent('download'), statement(page, 'pdf')]);
  expect(download.suggestedFilename()).toBe('document_81.pdf');
  await toast(page, 'PDF скачан файлом');
  await expect.poll(() => page.evaluate(() => window.pdfAddresses.size), { timeout: 8000 }).toBe(0);
});

test('при разрешённой вкладке браузер открывает PDF для печати', async ({ page }) => {
  await page.route(render, r => r.fulfill({ contentType: 'application/pdf', body: '%PDF-1.7' }));
  await page.evaluate(() => { window.open = (url, target) => { window.printTarget = { url, target }; return window; }; });
  await statement(page, 'pdf');
  const { url, target } = await page.evaluate(() => window.printTarget);
  expect(target).toBe('_blank');
  expect(url).toMatch(/^blob:/);
  await toast(page, 'PDF готов');
});

test('ошибки периода и шаблона останавливают печать до создания окна', async ({ page }) => {
  await page.route(period, r => fail(r, 'нет назначенного отсутствия'), { times: 1 });
  await statement(page, 'print');
  await toast(page, 'Сначала сохраните отсутствие');
  await page.route(period, r => fail(r, 'Нет доступа к периоду'), { times: 1 });
  await statement(page, 'print');
  await toast(page, 'Нет доступа к периоду');
  await page.evaluate(() => { window.state.doc = null; });
  await page.route('**/api/settings', r => fail(r, 'Настройки недоступны'));
  await statement(page, 'print');
  await toast(page, 'Настройки недоступны');
  await expect(page.locator('iframe[title="Заявление"]')).toHaveCount(0);
});

test('возврат на страницу закрывает печать при отказе проверки сессии', async ({ page }) => {
  const context = '**/api/auth/context';
  await page.route('**/api/docs/print', async route => {
    const { auth_context } = await (await page.request.get('/api/auth/context')).json();
    await route.fulfill({ body: '<p>Проверка печати</p>', headers: { 'X-Butler-Auth-Context': auth_context } });
  });
  await page.evaluate(async () => {
    const { printWindow } = await import('/static/js/modules/docs.js');
    await printWindow('Проверка', '<p>Печать</p>');
  });
  const frame = page.locator('iframe[title="Проверка"]');
  await expect(frame).toHaveCount(1);
  await page.route(context, r => r.fulfill({ status: 503, body: '' }));
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(frame).toHaveCount(0);
});

test('отказ при выгрузке заявления сохраняет причину и номер ошибки без JSON', async ({ page }) => {
  await page.route(period, r => fail(r, 'нет назначенного отсутствия'), { times: 1 });
  await statement(page, 'docx');
  await toast(page, 'Сначала сохраните отсутствие');
  await page.route(period, r => r.fulfill({ json: { start: sample.start, end: sample.end, shift: { doc_type: 'vacation_paid' } } }));
  await page.route(render, r => r.fulfill({ status: 503, body: 'Unavailable' }));
  await statement(page, 'pdf');
  await toast(page, 'Ошибка 503');
});
