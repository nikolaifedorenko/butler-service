import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const punches = '**/api/punches';
const entry = { employee: 'Миронов', kind: 'OUT', id: 731, ts: '2026-04-03T18:15:00', source: 'manual' };
const refresh = page => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
const skipRights = (page, ...rights) => page.evaluate(skip => {
  window.state.perms = window.state.perms.filter(p => !skip.includes(p));
}, rights);

test('доска различает приход вне графика, ожидаемого сотрудника и пустой зал', async ({ page }) => {
  await prepare(page);
  const data = { now: entry.ts, expected_now: 1, at_work_now: 2, open_session_cards: [
    { employee_id: 751, expected_today: false, minutes_open: 120, open_since_hm: '16:15' },
    { employee_id: 752, expected_today: true, shift_today_hm: [], open_since_hm: '17:30', minutes_open: 45 },
  ], yet_to_come: [{ employee_id: 753, expected_at_hm: '19:00', already_started: false }] };
  await page.route('**/api/presence/board', r => r.fulfill({ json: data }));
  await open(page, 'marks');
  const board = page.locator('#mk-body');
  await expect(board.locator('.presence-card .nm')).toHaveText(['751', '752', '753']);
  await expect(board).toContainText('не ожидался');
  await expect(board).toContainText('ожидается');
  await expect(board.locator('.late')).toHaveCount(0);
  data.open_session_cards = [];
  data.at_work_now = 0;
  await click(page, '#mk-refresh');
  await expect(board).toContainText('Сейчас никто не отмечен на работе');
});

test('журнал только для чтения допускает пустой месяц и неизвестный источник данных', async ({ page }) => {
  await prepare(page);
  await skipRights(page, 'punches.manage', 'punches.punch_for_others');
  await page.route(punches + '?*', r => r.fulfill({ json: [{ ...entry, source: 'терминал' }, { ...entry, id: 732, source: '' }] }));
  await open(page, 'marks');
  await expect(page.locator('#pj-body')).toContainText('терминал');
  await expect(page.locator('#pj-add, [data-pj-del]')).toHaveCount(0);
  await page.locator('#pj-month').fill('');
  await expect(page.locator('#pj-body')).toContainText('Выберите месяц');
});

test('без права ввода задним числом ставится одиночная отметка на текущее время', async ({ page }) => {
  await prepare(page);
  await skipRights(page, 'punches.backfill');
  await page.route(punches, r => r.fulfill({ json: {} }));
  await open(page, 'marks');
  await click(page, '#pj-add');
  await expect(page.locator('#pf-ts, #pf-kind option[value=session]')).toHaveCount(0);
  await page.locator('#pf-kind').selectOption('out');
  const [req] = await Promise.all([page.waitForRequest(punches), click(page, '#modal [data-save]')]);
  expect(req.postDataJSON()).toMatchObject({ kind: 'out', employee_id: expect.any(Number) });
  expect(req.postDataJSON()).not.toHaveProperty('ts');
  await toast(page, 'Отметка поставлена');
});

test('выход из режима пары не отправляет время ухода и не закрывает следующее окно', async ({ page }) => {
  await prepare(page);
  const gate = Promise.withResolvers();
  await page.route(punches, async r => { await gate.promise; return r.fulfill({ json: { message: 'Отметка принята' } }); });
  await open(page, 'marks');
  await click(page, '#pj-add');
  const kind = page.locator('#pf-kind');
  await kind.selectOption('session');
  await click(page, '#modal [data-save]');
  await expect(page.locator('#pf-ts')).toBeFocused();
  await page.locator('#pf-end').fill('2026-04-03T18:15');
  await kind.selectOption('in');
  await expect(page.locator('#pf-end')).toBeHidden();
  try {
    const [req] = await Promise.all([page.waitForRequest(punches), click(page, '#modal [data-save]')]);
    expect(req.postDataJSON()).not.toHaveProperty('end_ts');
    await page.keyboard.press('Escape');
    await page.locator('#pj-add').press('Enter');
  } finally { gate.resolve(); }
  await toast(page, 'Отметка принята');
  await expect(kind).toBeVisible();
});

test('отмена ухода без предупреждения обновляет журнал', async ({ page }) => {
  await prepare(page);
  let rows = [entry];
  await page.route(punches + '?*', r => r.fulfill({ json: rows }));
  await page.route(punches + '/731', r => { rows = []; return r.fulfill({ json: {} }); });
  await open(page, 'marks');
  await click(page, '[data-pj-del="731"]');
  await expect(page.locator('#modal')).toContainText('уход');
  await click(page, '[data-yes]');
  await toast(page, 'Отметка отменена');
  await expect(page.locator('#pj-body')).toContainText('Отметок за месяц нет');
});

test('ручная смена, история менеджера и описание переработки после смены раздела', async ({ page }) => {
  await prepare(page, 'ivanov');
  const status = await (await page.request.get('/api/punches/status')).json();
  Object.assign(status, { expected: [], shift: { source: 'manual', start_hm: '08:00', end_hm: '20:00' } });
  await page.route(punches + '/status', r => r.fulfill({ json: status }));
  let rows = [entry];
  await page.route(punches + '?*', r => r.fulfill({ json: rows }));
  await open(page, 'me');
  await expect(page.locator('#view-me .me-shift')).toContainText('ручная смена');
  await expect(page.locator('#view-me .me-shift')).toContainText('ожидается вся смена');
  await expect(page.locator('#me-history')).toContainText('добавлено менеджером');
  await click(page, '[data-note="731"]');
  await expect(page.locator('#ot-note')).toHaveValue('');
  await page.keyboard.press('Escape');
  await page.evaluate(async () => (await import('/static/js/modules/me.js')).openOtNoteModal(731, 'Подмена', 1.5));
  await expect(page.locator('#modal')).toContainText('Переработка 1,5 ч');
  await page.route(punches + '/731/note', r => r.fulfill({ json: {} }));
  await open(page, 'today');
  await click(page, '#modal [data-save]');
  await toast(page, 'Описание переработки сохранено');
  rows = [];
  await open(page, 'me');
  await expect(page.locator('#me-history')).toContainText('Отметок пока нет');
});

test('кар сотрудника и закреплённый кар различаются при смене доступности', async ({ page }) => {
  await prepare(page, 'ivanov');
  const strip = page.locator('#car-strip');
  const assigned = { id: 12, number: 'А12', status: 'busy', status_title: 'Занят', holder_name: 'Серов' };
  const spare = { id: 13, number: 'Б13', status: 'free' };
  let data = { cars: [assigned, spare], me: { assigned: 12, free_recommended: 13 } };
  await page.route('**/api/cars', r => r.fulfill({ json: data }));
  await open(page, 'me');
  await expect(strip).toContainText('место не указано');
  await expect(strip).toContainText('Закреплён за вами: №А12');
  await expect(strip).toContainText('у Серов');
  assigned.holder_name = '';
  await refresh(page);
  await expect(strip).toContainText('у другого');
  Object.assign(assigned, { status: 'repair', status_title: 'В ремонте' });
  await refresh(page);
  await expect(strip).toContainText('сейчас в ремонте');
  data = { cars: [{ ...spare, status: 'busy', status_title: 'Занят', has_key: false }], me: { held: 13 } };
  await refresh(page);
  await expect(strip).toContainText('Вы держите кар №Б13');
  await expect(strip).not.toContainText('ключ у вас');
  Object.assign(data.cars[0], { status: 'reserved', status_title: 'Зарезервирован' });
  await refresh(page);
  await expect(strip.locator('.badge.muted')).toHaveText('Зарезервирован');
  data = {};
  await refresh(page);
  await expect(strip).toContainText('Свободных каров нет');
});

for (const error of [false, true]) {
  test('поздний ' + (error ? 'отказ' : 'ответ') + ' загрузки статуса не заменяет повторный запрос', async ({ page }) => {
    await prepare(page, 'ivanov');
    const url = punches + '/status';
    const status = await (await page.request.get('/api/punches/status')).json();
    const gate = Promise.withResolvers();
    await page.route(url, async r => {
      await gate.promise;
      return error ? fail(r, 'Старый запрос') : r.fulfill({ json: { ...status, on_shift: true } });
    }, { times: 1 });
    const [request] = await Promise.all([page.waitForRequest(url), open(page, 'me')]);
    try {
      await page.route(url, r => r.fulfill({ json: { ...status, on_shift: false, punch_in_allowed: true } }));
      await open(page, 'me');
      await expect(page.locator('#punch-btn')).toContainText('Пришёл на работу');
    } finally { gate.resolve(); }
    await (await request.response()).finished();
    await expect(page.locator('#punch-btn')).toContainText('Пришёл на работу');
  });
}

test('пустой ответ списка сотрудников скрывает ввод за другого в журнале и оставляет фильтр', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/employees', r => r.fulfill({ status: 204 }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await open(page, 'marks');
  await expect(page.locator('#pj-emp option')).toHaveText('Все сотрудники');
  await expect(page.locator('#pj-add')).toHaveCount(0);
});
