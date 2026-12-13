import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const leave = page => page.evaluate(async () => (await import('/static/js/core.js')).publishAuthContext());
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
const presence = '**/api/presence/board';

for (const [view, url] of [['timesheet', '**/api/tabel?*'], ['mgmt', '**/api/mgmt?*'], ['fact', '**/api/fact/month?*'],
  ['me', '**/api/punches?*'], ['marks', presence]]) {
  test('ответ после выхода не возвращает таймеры и данные раздела ' + view, async ({ page }) => {
    await prepare(page, view === 'me' ? 'ivanov' : 'admin');
    const gate = Promise.withResolvers();
    await page.route(url, async r => { await gate.promise; return fail(r, 'Сообщение прежней сессии'); });
    const [req] = await Promise.all([page.waitForRequest(url), open(page, view)]);
    try { await leave(page); } finally { gate.resolve(); }
    await (await req.response()).finished();
    await settle(page);
    await expect(page.locator('#login-screen')).toBeVisible();
    expect(await page.evaluate(() => window.state.timers.length)).toBe(0);
    await expect(page.locator('#app')).not.toContainText('Сообщение прежней сессии');
  });
}

for (const error of [false, true]) {
  test('поздний ' + (error ? 'отказ' : 'ответ') + ' доски не заменяет свежие данные', async ({ page }) => {
    await prepare(page);
    const gate = Promise.withResolvers();
    const data = { now: '2026-12-05T15:00:00', expected_now: 1, at_work_now: 0, open_session_cards: [], yet_to_come: [] };
    await page.route(presence, async r => {
      await gate.promise;
      return error ? fail(r, 'Старый отказ') : r.fulfill({ json: { ...data, now: '2026-12-05T11:00:00' } });
    }, { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(presence), open(page, 'marks')]);
    try {
      await page.route(presence, r => r.fulfill({ json: data }));
      await open(page, 'marks');
      await expect(page.locator('#mk-now')).toContainText('15:00');
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await settle(page);
    await expect(page.locator('#mk-now')).toContainText('15:00');
    await expect(page.locator('#mk-body')).not.toContainText('Старый отказ');
  });
}

test('запоздалая отметка прежней сессии не отображается после выхода', async ({ page }) => {
  await prepare(page, 'ivanov');
  const gate = Promise.withResolvers();
  const url = '**/api/punches';
  await page.route(url, async r => { await gate.promise; return fail(r, 'Прежняя смена'); });
  await open(page, 'me');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#punch-btn')]);
  try { await leave(page); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#toast-host')).not.toContainText('Прежняя смена');
});

test('отмена доступа к правилам и аудиту не запускает новый запрос после утраты прав', async ({ page }) => {
  await prepare(page);
  const calls = [];
  await page.route('**/api/audit?*', r => { calls.push('audit'); return fail(r, 'Аудит'); });
  await page.route('**/api/access', r => { calls.push('access'); return fail(r, 'Доступ'); });
  await page.evaluate(async () => {
    const { MODULE_SCREENS } = await import('/static/js/registry.js');
    const host = document.querySelector('#view-settings');
    for (const name of ['access', 'audit']) await MODULE_SCREENS[name].render(host);
  });
  expect(calls).toEqual([]);
});

test('сведения о лимитах подставляют значения по умолчанию при пропуске порогов', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/photos/limits', r => r.fulfill({ json: { photo_max_mb: null, video_max_mb: null } }));
  const hint = await page.evaluate(async () => {
    const { mediaHint, loadMediaLimits } = await import('/static/js/core.js');
    await loadMediaLimits();
    return mediaHint();
  });
  expect(hint).toBe('фото до 12 МБ, видео до 50 МБ');
});

test('запоздавшая история отметок не замещает повторно открытый список', async ({ page }) => {
  await prepare(page, 'ivanov');
  const gate = Promise.withResolvers();
  const url = '**/api/punches?*';
  await page.route(url, r => r.fulfill({ json: [] }));
  await page.route(url, async r => {
    await gate.promise;
    await r.fulfill({ json: [{ id: 2, kind: 'IN', ts: '2026-12-08T08:00:00', source: 'manual' }] });
  }, { times: 1 });
  const [first] = await Promise.all([page.waitForRequest(url), open(page, 'me')]);
  const history = page.locator('#me-history');
  try {
    await open(page, 'me');
    await expect(history).toContainText('Отметок пока нет');
  } finally { gate.resolve(); }
  await (await first.response()).finished();
  await settle(page);
  await expect(history).toContainText('Отметок пока нет');
  await expect(history).not.toContainText('добавлено менеджером');
});
