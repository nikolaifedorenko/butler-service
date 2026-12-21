import { expect, test } from './fixtures.mjs';
import { click, open, prepare, fail, tab } from './visits.mjs';

const board = '**/api/stays/board/units?*';
const events = '**/api/stays/guest-events?*';
const guest = { id: 624, name: 'Леснов Игорь', guest_id: 624, role: 'main', editable: true, special_dates_soon: [],
  last_name: 'Леснов', first_name: 'Игорь', middle_name: '', preferences: {}, fields: {}, special_dates: [], links: [], stays: [], history: [] };
const day = '2026-11-06';
const details = '**/api/stays/guests/624';
const calendar = { month: '2026-11-01', today: day, filters: { guest_details: true, vip_codes: [] },
  events: [{ id: 'birthday:624', date: day, title: 'День рождения', kind: 'birthday', people: [{ ...guest, status: 'none' }] }] };
const settled = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
async function finish(page, req) {
  await (await req.response()).finished();
  await settled(page);
}

test('повторный запрос шахматки с клавиатуры игнорируется до ответа', async ({ page }) => {
  await prepare(page);
  const gate = Promise.withResolvers();
  let attempts = 0;
  await page.route(board, async r => {
    if (++attempts === 1) return fail(r, 'Ошибка шахматки');
    await gate.promise;
    return r.continue();
  });
  await open(page);
  const retry = page.locator('#sb-retry');
  const [req] = await Promise.all([page.waitForRequest(board), retry.press('Enter')]);
  try {
    await expect(retry).toHaveAttribute('aria-disabled', 'true');
    await retry.press('Enter');
  } finally { gate.resolve(); }
  await finish(page, req);
  await expect(page.locator('#stays-body .sb-grid')).toBeVisible();
  expect(attempts).toBe(2);
});

test('при уходе с шахматки старое чтение брони не выводит ошибку в другом разделе', async ({ page }) => {
  await prepare(page);
  const url = '**/api/stays/reservations/*/card';
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; return fail(r, 'Ошибка старой брони'); });
  await page.route('**/api/stays/reservations/*/history', r => r.fulfill({ json: [] }));
  await open(page);
  const [req] = await Promise.all([page.waitForRequest(url), page.locator('#stays-body button[data-bar]').first().click()]);
  try { await page.locator('[data-stab=bookings]').press('Enter'); }
  finally { gate.resolve(); }
  await finish(page, req);
  await expect(page.locator('#bk-total')).toBeVisible();
  await expect(page.locator('#toast-host')).not.toContainText('Ошибка старой брони');
});

test('повтор загрузки табло не отбирает фокус при смене вкладки', async ({ page }) => {
  await prepare(page);
  await open(page);
  const url = '**/api/stays/day?*';
  await page.route(url, r => fail(r, 'Ошибка дня'), { times: 1 });
  await tab(page, 'day');
  await expect(page.locator('#stays-body').getByText('Повторить')).toBeVisible();
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await r.continue(); });
  const [req] = await Promise.all([page.waitForRequest(url), page.locator('#stays-body').getByText('Повторить').click()]);
  try { await tab(page, 'bookings'); } finally { gate.resolve(); }
  await finish(page, req);
  await expect(page.locator('#bk-total')).toBeVisible();
  await expect(page.locator('[data-stab=bookings]')).toBeFocused();
});

test('сотрудник с доступом только к загрузке не открывает общее табло через быстрый переход', async ({ page }) => {
  await prepare(page, 'sluzhba');
  const state = await page.evaluate(async () => {
    const { openTodayDayBoard, staysState } = await import('/static/js/modules/stays.js');
    openTodayDayBoard();
    return { view: window.state.view, pending: staysState.nextDayBoard };
  });
  expect(state.view).not.toBe('stays');
  expect(state.pending).toBeFalsy();
});

test('после переноса дня рождения фокус при закрытии карточки возвращается к дню', async ({ page }) => {
  await prepare(page);
  await page.route(events, r => r.fulfill({ json: calendar }));
  await page.route(details, r => r.fulfill({ json: { ...guest, birth_date: '1996-11-06', revision: 2 } }));
  await page.route(details + '/card', r => r.fulfill({ json: guest }));
  await page.route(details + '/prefs', r => r.fulfill({ json: [] }));
  await page.route(details + '/family', r => r.fulfill({ json: { people: [guest], links: [], parents: [], kin: [] } }));
  await open(page, 'guestevents');
  await click(page, '[data-ge-guest="624"]');
  await click(page, '#gc-edit');
  await page.locator('#gf-birth').fill('1996-11-07');
  await page.route(events, r => r.fulfill({ json: { ...calendar, events: [] } }));
  const [req] = await Promise.all([page.waitForRequest(events), click(page, '#modal [data-save]')]);
  await finish(page, req);
  await expect(page.locator('[data-ge-guest="624"]')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.locator('[data-ge-date="' + day + '"]')).toBeFocused();
});

test('профиль батлера после исчезновения гостя из смены возвращает фокус на заголовок', async ({ page }) => {
  await prepare(page, 'ivanov');
  const today = '**/api/stays/mine/today';
  const booking = { reservation_id: 988, check_in: day, check_out: '2026-11-08', status: 'confirmed', guests: [guest], logistics: [] };
  await page.route(today, r => r.fulfill({ json: { date: day, reservations: [booking] } }));
  await page.route('**/api/stays/mine/guests/624', r => r.fulfill({ json: guest }));
  await page.route(details, r => r.fulfill({ json: { ...guest, revision: 1 } }));
  await open(page, 'mystays');
  await click(page, '[data-mine-guest="624"]');
  await click(page, '#mg-edit');
  await page.locator('#gf-food').fill('Орехи');
  await page.route(today, r => r.fulfill({ json: { date: day, reservations: [] } }));
  await click(page, '#modal [data-save]');
  await expect(page.locator('[data-mine-guest="624"]')).toHaveCount(0);
  await expect(page.locator('#view-mystays h2')).toBeFocused();
});

test('поздний ответ семейного дерева не открывает закрытый редактор и не уводит фокус', async ({ page }) => {
  await prepare(page, 'ivanov');
  const person = { ...guest, id: 625, name: 'Леснова Вера' };
  const family = { people: [guest, person], parents: [], kin: [], links: [{ id: 9, a: 624, b: 625, kind: 'spouse', editable: true }] };
  await page.route(details + '/family', r => r.fulfill({ json: family }));
  await page.evaluate(async () => {
    const { openBoardFamily } = await import('/static/js/modules/stays_family_canvas.js');
    openBoardFamily({ id: 624, name: 'Леснов Игорь' });
  });
  const trigger = page.locator('[data-family-control=union-add-9]');
  await expect(trigger).toBeVisible();
  const url = details + '/family';
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: family }); });
  const [req] = await Promise.all([page.waitForRequest(url), trigger.press('Enter')]);
  try { await page.keyboard.press('Escape'); } finally { gate.resolve(); }
  await finish(page, req);
  await expect(page.locator('[data-family-canvas-editor]')).toHaveCount(0);
  await expect(page.locator('[data-family-person="624"]')).toBeVisible();
  await expect(trigger).toBeFocused();
});

test('на переполненной схеме каждая линия ребёнка остаётся между родителями', async ({ page }) => {
  await prepare(page);
  // 40 взрослых с прежними партнёрами, 20 бывших браков с общими детьми.
  // Все видны от гостя 20 за шесть шагов. Пары симметричны относительно центра:
  // у самой узкой пары свободные дорожки для детей уже заняты.
  const people = Array.from({ length: 60 }, (_, i) => ({ id: i + 1, name: 'Гость ' + (i + 1) }));
  const links = [];
  const link = (a, b, kind) => links.push({ id: links.length + 1, a, b, kind, former: kind !== 'parent' });
  for (let i = 1; i < 40; i++) link(i, i + 1, 'partner');
  for (const id of [5, 13, 28, 36, 2]) link(Math.min(20, id), Math.max(20, id), 'partner');
  for (let i = 1; i <= 20; i++) {
    link(i, 41 - i, 'spouse');
    link(i, 40 + i, 'parent');
    link(41 - i, 40 + i, 'parent');
  }
  const diagram = await page.evaluate(async data => {
    const { familyLayout } = await import('/static/js/modules/stays_family_layout.js');
    return familyLayout(data);
  }, { people, links });
  const children = diagram.edges.filter(e => e.kind === 'parent');
  expect(children).toHaveLength(20);
  const byId = new Map(diagram.nodes.map(n => [n.id, n]));
  for (const edge of children) {
    const [target] = edge.targets;
    const i = target.id - 40;
    expect(target.links.map(l => l.a)).toEqual([i, 41 - i]);
    const x = Number(edge.path.split(' ')[1]);
    expect(x).toBeGreaterThan(byId.get(i).x);
    expect(x).toBeLessThan(byId.get(41 - i).x);
    expect(edge.path).not.toMatch(/undefined|NaN/);
  }
});

test('последний переход побеждает отложенную загрузку шахматки, календаря и дерева', async ({ page }) => {
  await prepare(page);
  const reads = [];
  for (const url of [board, events, details + '/family']) {
    await page.route(url, r => { reads.push(r.request().url()); return r.continue(); });
  }
  await page.evaluate(async () => {
    const { openBoardFamily } = await import('/static/js/modules/stays_family_canvas.js');
    window.navigate('stays');
    window.navigate('guestevents');
    openBoardFamily({ id: 624, name: 'Леснов Игорь' });
    window.navigate('guests');
  });
  await expect(page.locator('#gl-q')).toBeVisible();
  await settled(page);
  expect(reads).toEqual([]);
  await expect(page.locator('#view-guestfamily .family-canvas')).toHaveCount(0);
});

test('переход с объектов на табло восстанавливает фокус после исчезновения кнопки новой брони', async ({ page }) => {
  await prepare(page);
  await open(page);
  await expect(page.locator('#stays-body .sb-grid')).toBeVisible();
  await page.locator('#sb-new').focus();
  await page.evaluate(async () => (await import('/static/js/modules/stays.js')).openTodayDayBoard());
  await expect(page.locator('#db-date')).toBeVisible();
  await expect(page.locator('[data-stab=day]')).toBeFocused();
});

test('закрытие поиска и календарной карточки после перехода не возвращает фокус в прежний раздел', async ({ page }) => {
  await prepare(page);
  await open(page);
  await click(page, '#sb-find-guest');
  await page.route(events, r => r.fulfill({ json: calendar }));
  await page.route(details + '/card', r => r.fulfill({ json: guest }));
  await page.route(details + '/prefs', r => r.fulfill({ json: [] }));
  await page.route(details + '/family', r => r.fulfill({ json: { people: [guest], links: [], parents: [], kin: [] } }));
  await open(page, 'guestevents');
  await page.keyboard.press('Escape');
  await expect(page.locator('#sb-find-guest')).not.toBeFocused();
  await click(page, '[data-ge-guest="624"]');
  await expect(page.locator('#drawer-title')).toContainText('Леснов');
  await open(page, 'guests');
  await page.keyboard.press('Escape');
  await expect(page.locator('#drawer')).toBeHidden();
  await expect(page.locator('#view-guestevents :focus')).toHaveCount(0);
});

test('менеджер настраивает фонд без права сброса, у корневого узла нет родителя', async ({ page }) => {
  await prepare(page, 'smirnov');
  const base = '**/api/stays/fund';
  const draft = { id: 42, rev: 2, valid_from: '2090-01-01', status: 'draft' };
  await page.route(base + '/versions', r => r.fulfill({ json: [
    { ...draft, id: 41, valid_from: '2000-01-01', status: 'published' }, draft,
  ] }));
  await page.route(base + '/snapshot?*', r => r.fulfill({ json: { version: draft, groups: [], flags: [], categories: [], kinds: [], units: [] } }));
  await page.route(base + '/draft/diff', r => r.fulfill({ json: { groups: [], flags: [], categories: [], units: [] } }));
  await page.goto('/#/settings/stays_fund');
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  await expect(page.locator('#fund-in-prod')).toHaveCount(0);
  await click(page, '[data-fund-tab=tree]');
  await click(page, '#fund-node-add');
  await expect(page.locator('#fg-parent')).toHaveValue('');
  await page.keyboard.press('Escape');
  await click(page, '[data-fund-tab=excel]');
  await expect(page.locator('#fu-mode option')).toHaveCount(1);
  await expect(page.locator('#fu-mode')).toHaveValue('draft');
});

test('переход вверх по длинной шахматке оставляет выбранную бронь под закреплённой панелью', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 650 });
  await prepare(page);
  const data = await page.evaluate(async date => {
    const { staysPos } = await import('/static/js/modules/stays.js');
    const start = staysPos(date, 0);
    const units = Array.from({ length: 35 }, (_, i) => ({ unit_id: i + 1, label: 'Дом ' + (i + 1), category: 'Дом',
      categories: [], labels: [], group_path: [], group: '', flags: [], off: [] }));
    const bars = units.map(u => ({ unit_id: u.unit_id, reservation_id: u.unit_id, start: date, end: '2026-11-08',
      start_pos: start + 1, end_pos: start + 4, guests_count: 1, status: 'confirmed' }));
    return { days: [date, '2026-11-07', '2026-11-08'], bars, units, visibility: 'full', holds: [], blocks: [], warnings: [] };
  }, day);
  await page.route(board, r => r.fulfill({ json: data }));
  await open(page);
  const grid = page.locator('#stays-body .sb-grid');
  const toggle = grid.locator('[data-sec="none"]');
  await expect(grid).toBeVisible();
  if (!await grid.locator('button.sb-bar').count()) await toggle.click();
  const buttons = grid.locator('button.sb-bar');
  await expect(buttons).toHaveCount(35);
  await buttons.nth(29).focus();
  await buttons.nth(29).evaluate(el => el.scrollIntoView({ block: 'start' }));
  await page.keyboard.press('ArrowUp');
  const selected = buttons.nth(28);
  await expect(selected).toBeFocused();
  await expect.poll(() => selected.evaluate(el => {
    const panel = document.querySelector('.sb-units-toolbar').getBoundingClientRect();
    return el.getBoundingClientRect().top >= panel.bottom - 1;
  })).toBe(true);
  // При развороте телефона панель может перекрыть верхнюю строку уже прокрученной сетки.
  await page.setViewportSize({ width: 680, height: 310 });
  await grid.evaluate(el => {
    const content = el.closest('.content');
    content.scrollTop = content.scrollHeight;
  });
  await buttons.nth(27).evaluate(el => el.focus({ preventScroll: true }));
  await expect(buttons.nth(27)).toBeFocused();
  await expect.poll(() => buttons.nth(27).evaluate(el => {
    const panel = document.querySelector('.sb-units-toolbar').getBoundingClientRect();
    return el.getBoundingClientRect().top >= panel.bottom - 1;
  })).toBe(true);
});

test('настройка фильтра без доступа к именам сбрасывается без поля поиска гостя', async ({ page }) => {
  await prepare(page, 'sluzhba');
  await open(page);
  const scope = page.locator('#stays-body');
  await expect(scope.locator('.sb-grid')).toBeVisible();
  await expect(scope.locator('#sf-q')).toHaveCount(0);
  await page.route(board, r => r.fulfill({ json: { days: [day], visibility: 'occupancy', units: [], bars: [], holds: [], blocks: [], warnings: [] } }),
    { times: 1 });
  const toggle = scope.locator('.sf-toggle');
  if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
  await click(page, '#sf-esc');
  await scope.getByText('Сбросить фильтры', { exact: true }).click();
  await expect(scope.locator('#sf-esc')).not.toBeChecked();
  await expect(scope.locator('#sf-q')).toHaveCount(0);
});

test('после смены экрана сохранение профиля не перезагружает список батлера', async ({ page }) => {
  await prepare(page, 'ivanov');
  const today = '**/api/stays/mine/today';
  const booking = { reservation_id: 988, check_in: day, check_out: '2026-11-08', status: 'confirmed', guests: [guest], logistics: [] };
  let reads = 0;
  await page.route(today, r => { ++reads; return r.fulfill({ json: { date: day, reservations: [booking] } }); });
  await page.route('**/api/stays/mine/guests/624', r => r.fulfill({ json: guest }));
  await page.route(details, r => r.fulfill({ json: { ...guest, revision: 1 } }));
  await open(page, 'mystays');
  await click(page, '[data-mine-guest="624"]');
  await click(page, '#mg-edit');
  await page.locator('#gf-food').fill('Орехи');
  // «Сегодня» тоже загружает список смены. Учитываем его до сохранения.
  await Promise.all([page.waitForResponse(today), open(page, 'today')]);
  const before = reads;
  await click(page, '#modal [data-save]');
  await expect(page.locator('#toast-host')).toContainText('Гость сохранён');
  await expect(page.locator('#view-today')).toBeVisible();
  await settled(page);
  expect(reads).toBe(before);
});

test('смена сессии блокирует возврат из старого семейного дерева к шахматке', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [guest] }));
  await page.route(details + '/card', r => r.fulfill({ json: guest }));
  await page.route(details + '/prefs', r => r.fulfill({ json: [] }));
  await page.route(details + '/family', r => r.fulfill({ json: { people: [guest], links: [], parents: [], kin: [] } }));
  await open(page);
  await click(page, '#sb-find-guest');
  await page.locator('#sg-q').fill('Леснов');
  await click(page, '[data-sg-guest="624"]');
  await click(page, '[data-gc-family-open]');
  await expect(page.locator('[data-family-person="624"]')).toBeVisible();
  const back = page.getByRole('button', { name: 'К шахматке' });
  await page.route('**/api/auth/context', r => r.fulfill({ status: 503 }));
  const state = await back.evaluate(button => {
    document.cookie = 'tt_auth_context=replacement; path=/';
    button.click();
    return window.state.view;
  });
  expect(state).not.toBe('stays');
  await expect(page.locator('#login-screen')).toBeVisible();
});
