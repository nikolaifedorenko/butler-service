import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { signOutAfterResponse } from './branches-operations-session.mjs';

const period = '**/api/schedule/absence-period?*';
const print = '**/api/docs/print';
const base = { start: '2026-11-30', end: '2026-12-01' };
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const statement = (page, format = 'print', layer = '') => page.evaluate(async ([format, layer]) => {
  const docs = await import('/static/js/modules/docs.js');
  if (format === 'print') await docs.printAbsenceRequest(3, '2026-11-30', layer);
  else await docs.downloadAbsenceDoc(3, '2026-11-30', format, layer);
}, [format, layer]);

test.beforeEach(async ({ page }) => login(page, 'admin'));

test('источник отсутствия определяет раздел печати, код без шаблона не выгружается', async ({ page }) => {
  let response = { ...base, source: 'schedule' };
  await page.route(period, r => r.fulfill({ json: response }));
  await statement(page, 'print', 'tabel_code');
  await toast(page, 'в разделе «График»');
  response = { ...base, source: 'tabel_code' };
  await statement(page, 'docx', 'schedule');
  await toast(page, 'из раздела «Табель»');
  await statement(page, 'pdf');
  await toast(page, 'не привязан шаблон');
  response = { ...base, doc_type: 'vacation_paid' };
  await page.route('**/api/docs/render', r => r.fulfill({ status: 422, json: {} }));
  await statement(page, 'pdf');
  await toast(page, 'Ошибка 422');
});

test('печать по запасному шаблону подставляет интервал с часами и без часов', async ({ page }) => {
  const requests = [];
  let response = { ...base, shift: { doc_type: 'day_off_hours' }, partial: { from_time: '12:00', until_time: '15:00' } };
  await page.route(period, r => r.fulfill({ json: response }));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: {} }));
  await page.route(print, r => { requests.push(r.request().postDataJSON()); return r.fulfill({ status: 503 }); });
  await page.evaluate(() => { window.state.doc = { vacation: '{period} {intervals} {external}' }; });
  await statement(page);
  await toast(page, 'Печать не подготовилась');
  expect(requests[0].body).toContain('с 30.11.2026 по 01.12.2026 с 12:00 до 15:00 {external}');
  response = { ...response, hours: 3, shift: { doc_type: 'other' }, employee: { full_name: 'Иванов' } };
  await statement(page);
  expect(requests[1].body).toContain('с 12:00 до 15:00 (3 ч)');
});

test('при потере сессии до запуска печати запрос отсутствия не уходит', async ({ page }) => {
  let requests = 0;
  await page.route(period, r => { requests++; return r.abort(); });
  await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
  await page.evaluate(async () => {
    const docs = await import('/static/js/modules/docs.js');
    document.cookie = 'tt_auth_context=rotated; path=/';
    await docs.printAbsenceRequest(3, '2026-11-30');
  });
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(requests).toBe(0);
});

test('ошибка сессии во время чтения шаблонов отменяет печать', async ({ page }) => {
  await page.route(period, r => r.fulfill({ json: { ...base, doc_type: 'vacation_paid' } }));
  await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
  await page.route('**/api/docs/kinds', async r => {
    await page.evaluate(() => { document.cookie = 'tt_auth_context=rotated; path=/'; });
    await r.fulfill({ json: { kinds: [] } });
  });
  await statement(page);
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('iframe[title="Заявление"]')).toHaveCount(0);
});

test('временная потеря видимости и сообщения другого назначения не запускают печать дважды', async ({ page }) => {
  await page.clock.install();
  const context = '**/api/auth/context';
  const { auth_context } = await (await page.request.get('/api/auth/context')).json();
  await page.route(print, r => r.fulfill({ body: '<p>Тест</p>', headers: { 'X-Butler-Auth-Context': auth_context } }));
  await page.evaluate(async () => {
    const { printWindow } = await import('/static/js/modules/docs.js');
    await printWindow('Печать', '<p>Тест</p>');
  });
  const frame = page.locator('iframe[title="Печать"]');
  await expect(frame).toHaveCount(1);
  const requests = [];
  page.on('request', req => { if (new URL(req.url()).pathname === '/api/auth/context') requests.push(req); });
  const gate = Promise.withResolvers();
  await page.route(context, async r => { await gate.promise; await r.fulfill({ json: { auth_context } }); });
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    delete document.hidden;
  });
  try {
    await frame.contentFrame().locator('body').evaluate(() => parent.postMessage({ type: 'loaded' }, parent.location.origin));
    await Promise.all([page.waitForRequest(context), frame.contentFrame().locator('body')
      .evaluate(() => parent.postMessage({ butler_print_ready: true }, parent.location.origin))]);
    expect(requests).toHaveLength(1);
    await page.clock.fastForward(5100);
    await frame.evaluate(f => { f.srcdoc = '<p>Заменено</p>'; });
    await expect(frame.contentFrame().locator('body')).toHaveText('Заменено');
  } finally { gate.resolve(); }
  await expect(frame).toHaveCount(0);
});

test('пустой шаблон заявления не отправляется на печать', async ({ page }) => {
  await page.route(period, r => r.fulfill({ json: { ...base, doc_type: 'vacation_paid' } }));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [] } }));
  const bodies = [];
  await page.route(print, r => { bodies.push(r.request().postDataJSON().body); return r.fulfill({ status: 503 }); });
  await page.evaluate(() => { window.state.doc = { vacation: '' }; });
  await statement(page);
  expect(bodies).toEqual([]);
  await toast(page, 'Не заполнен шаблон заявления');
});

for (const path of ['/api/settings', '/api/docs/kinds']) {
  test('смена сессии после чтения шаблона отменяет печать — ' + path, async ({ page }) => {
    const prints = [];
    await page.route(period, r => r.fulfill({ json: { ...base, doc_type: 'vacation_paid' } }));
    await page.route('**/api/settings', r => r.fulfill({ json: { doc: { vacation: 'Шаблон' } } }));
    await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [{ code: 'vacation_paid', text: 'Заявление' }] } }));
    await page.route(print, r => { prints.push(r.request()); return r.abort(); });
    await page.evaluate(() => { window.state.doc = null; window.state.docKinds = []; });
    await signOutAfterResponse(page, path);
    await statement(page);
    await expect(page.locator('#login-screen')).toBeVisible();
    expect(prints).toHaveLength(0);
    expect(await page.evaluate(() => window.state.docKinds?.length || 0)).toBe(0);
  });
}

test('выход во время подготовки фрейма не позволяет вставить документ в страницу', async ({ page }) => {
  const { auth_context } = await (await page.request.get('/api/auth/context')).json();
  await page.route(print, r => r.fulfill({ body: '<p>Тест</p>', headers: { 'X-Butler-Auth-Context': auth_context } }));
  const inserted = await page.evaluate(async () => {
    const { printWindow } = await import('/static/js/modules/docs.js');
    const create = document.createElement;
    const observer = new MutationObserver(records => {
      for (const record of records) for (const node of record.addedNodes) if (node.tagName === 'IFRAME') mounted = true;
    });
    let mounted = false;
    observer.observe(document.body, { childList: true });
    // Из соседней вкладки уже доступно событие выхода, пока браузер готовит печатный документ.
    document.createElement = function (name, ...rest) {
      if (name === 'iframe') localStorage.setItem('butler.auth-context.v1', JSON.stringify({ context: null, eventId: crypto.randomUUID() }));
      return create.call(this, name, ...rest);
    };
    try { await printWindow('Печать', '<p>Тест</p>'); }
    finally { document.createElement = create; observer.disconnect(); }
    return mounted;
  });
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(inserted).toBe(false);
});
