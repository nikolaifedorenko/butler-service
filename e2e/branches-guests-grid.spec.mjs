import { expect, test } from './fixtures.mjs';
import { click, open, prepare, fail, tab, toast } from './visits.mjs';

const board = '**/api/stays/board/units?*';
const date = '2026-12-01';
const path = '**/api/stays/reservations/713/';
const guest = { guest_id: 1, guest: 'Серов', role: 'main', date_from: date, date_to: '2026-12-03' };
const card = { id: 713, status: 'confirmed', check_in: date, check_out: '2026-12-03',
  segments: [], companions: [{ kind: 'guide', description: 'Гид' }], occupants: [guest], upgrade: 'Апгрейд', vip_code: { code: '17', archived: true },
  escort: { required_nights: 2, reasons: [] }, logistics: [{ time: '14:00', description: 'Автомобиль' }] };
const show = page => page.evaluate(async () => (await import('/static/js/modules/stays.js')).openReservationCard(713));
const after = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
test.beforeEach(async ({ page }) => { await prepare(page); });

test('карточка различает частичное совпадение, неизвестные и невыполненные пожелания', async ({ page }) => {
  await page.route(path + 'history', r => r.fulfill({ json: [{ ts: date + 'T10:00', title: 'Создана', actor: 'Редактор' }] }));
  await page.route(path + 'edit-lease', r => r.fulfill({ json: { editor: null } }));
  await page.route('**/api/stays/guests/1/family', r => fail(r, 'Ошибка семьи'));
  await page.route('**/api/stays/guests/1/card', r => fail(r, 'Отказ профиля'));
  for (const [kind, met] of [['partial', false], ['none', null], ['unmet', false]]) {
    const pref = { partial: kind === 'partial', title: 'Расположение', met };
    await page.route(path + 'card', r => r.fulfill({ json: { ...card, pref } }), { times: 1 });
    await show(page);
    await expect(page.locator('[data-pref-status]')).toHaveAttribute('data-pref-status', kind);
    for (const text of ['#713', 'Апгрейд', '17 (в архиве)', 'Автомобиль', 'guide — Гид']) await expect(page.locator('#modal')).toContainText(text);
    if (kind !== 'unmet') await page.keyboard.press('Escape');
  }
  await click(page, '[data-family="1"]');
  const box = page.locator('[data-family-box="1"]');
  await expect(box).toContainText('Ошибка семьи');
  await expect(box).not.toHaveAttribute('data-loaded', '1');
  await click(page, '[data-guest-card="1"]');
  await toast(page, 'Отказ профиля');
});

test('доступ к правке запрашивается лишь раз, старые ответы не трогают закрытую карточку', async ({ page }) => {
  await page.route(path + 'card', r => r.fulfill({ json: card }));
  await page.route(path + 'history', r => r.fulfill({ json: [] }));
  const gate = Promise.withResolvers();
  const url = path + 'edit-lease';
  const requests = [];
  await page.route(url, async r => {
    const method = r.request().method();
    requests.push(method);
    await gate.promise;
    return method === 'GET' ? r.fulfill({ json: { editor: 'Иванов' } }) : fail(r, 'Поздний отказ');
  });
  const [check] = await Promise.all([page.waitForRequest(url), show(page)]);
  const edit = page.locator('#rc-edit');
  const [claim] = await Promise.all([page.waitForRequest(url), edit.click()]);
  try {
    await edit.press('Enter');
    await page.keyboard.press('Escape');
    await expect(page.locator('#modal')).toBeHidden();
  } finally { gate.resolve(); }
  for (const req of [check, claim]) await (await req.response()).finished();
  await after(page);
  expect(requests).toEqual(['GET', 'POST']);
  await expect(page.locator('#toast-host')).not.toContainText('Поздний отказ');
});

test('собственная бронь без состава получает пояснение и закрывается без редактора', async ({ page }) => {
  await page.evaluate(async data => (await import('/static/js/modules/stays.js')).openOwnReservationCard(data),
    { ...card, reservation_id: card.id, guests: [] });
  await expect(page.locator('#modal')).toContainText('Состав гостей пока не указан');
  await expect(page.locator('#rc-edit')).toHaveCount(0);
});

test('пустая шахматка отличается от пустого результата фильтра', async ({ page }) => {
  await page.route(board, r => r.fulfill({ json: { days: [date], units: [], bars: [], blocks: [], holds: [], warnings: [] } }));
  await open(page);
  await expect(page.locator('#stays-body')).toContainText('Нет объектов в этом месяце');
  await expect(page.getByRole('button', { name: 'Сбросить фильтры' })).toHaveCount(0);
});

test('шахматка скрывает отрезки вне месяца и выбирает ближайшую бронь по стрелке вверх', async ({ page }) => {
  const data = await page.evaluate(async date => {
    const { staysPos } = await import('/static/js/modules/stays.js');
    const base = staysPos(date, 0);
    const days = Array.from({ length: 15 }, (_, i) => date.slice(0, 8) + String(i + 1).padStart(2, '0'));
    const unit = id => ({ unit_id: id, label: String(id), category: 'Вилла', categories: [{ category_id: 999 },
      { category_id: 998, from: days[4] }], labels: [], group_path: [907, 908], group: 'Виллы', flags: [900, 901, 902, 903], off: [[days[0], days[0], 'renovation']] });
    const bar = (id, u, a, b) => ({ unit_id: u, reservation_id: id, start: days[1], end: days[5],
      start_pos: base + a, end_pos: base + b, guests_count: 1, status: 'confirmed' });
    const block = (id, a, b) => ({ ...bar(0, 101, a, b), block_id: id, slot: 1 });
    return { days, units: [unit(101), unit(102)], warnings: [], visibility: 'full',
      bars: [bar(1, 101, 1, 6), bar(2, 101, 10, 14), bar(3, 102, 8, 15), bar(4, 101, -4, -1), bar(5, 102, 33, 39)],
      blocks: [block(1, -2, -1), block(2, 17, 18), block(3, 38, 41)],
      holds: [{ ...bar(0, 101, 24, 25), id: 802, title: '' }] };
  }, date);
  await page.route(board, r => r.fulfill({ json: data }));
  await page.route('**/api/stays/fund/snapshot?*', async r => {
    const snap = await (await r.fetch()).json();
    const flags = [{ id: 901, title: 'Море', group_id: 1 }, { id: 902, title: 'Сейф', group_id: 2 },
      { id: 903, title: 'Камин', group_id: null }];
    const groups = [{ id: 1, show: true, symbol: '≋' }, { id: 2, show: false, symbol: 'С' }];
    await r.fulfill({ json: { ...snap, flags, flag_groups: groups } });
  });
  await open(page);
  await click(page, '[data-sec="907"]');
  const marks = page.locator('[data-unit-row="101"] .sb-unit');
  await expect(marks.locator('[title="Море"]')).toHaveText('≋');
  await expect(marks.locator('[title="Сейф"]')).toHaveCount(0);
  await expect(marks.locator('[title="Камин"]')).toBeVisible();
  const grid = page.locator('#stays-body .sb-grid');
  await expect(grid.locator('[data-unit-row="101"] .sb-off')).toHaveAttribute('title', 'renovation');
  await expect(grid.locator('button[data-bar]')).toHaveCount(3);
  await expect(grid.locator('[data-block]')).toHaveText('Блок');
  await expect(grid.locator('[data-hold]')).toHaveText('OOO');
  await expect(grid.locator('[data-unit-row="101"] .sb-change')).toContainText('#998');
  await expect(grid.locator('[data-sec="908"]')).toContainText('#908');
  const button = grid.locator('[data-bar="2"]');
  await grid.locator('[data-bar="3"]').press('ArrowUp');
  await expect(button).toBeFocused();
  await button.press('ArrowUp');
  await expect(button).toBeFocused();
  await button.focus();
  await grid.locator('[data-sec="907"]').evaluate(section => section.click());
  await expect(grid.locator('button[data-bar]')).toHaveCount(0);
  await expect(grid).toBeFocused();
  await grid.locator('.sb-head .sb-unit').dblclick();
  await expect(page.locator('#modal')).toBeHidden();
});

test('некорректный ответ поиска можно повторить, старый отказ не отменяет новый ввод', async ({ page }) => {
  await open(page);
  const path = '**/api/stays/guests?details=1*';
  await page.route(path, r => r.fulfill({ json: [] }));
  await page.route(path, r => r.fulfill({ json: {} }), { times: 1 });
  await click(page, '#sb-find-guest');
  const input = page.locator('#sg-q');
  await input.fill('А');
  await expect(page.locator('[data-sg-res]')).toContainText('хотя бы два');
  await input.fill('Анна');
  await expect(page.locator('[data-sg-res]')).toContainText('Поиск не загрузился');
  const gate = Promise.withResolvers();
  await page.route(path, async r => { await gate.promise; await fail(r, 'Ошибка поиска'); }, { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(path), input.fill('Аннушка')]);
  try {
    await input.fill('Антон');
    await expect(page.locator('[data-sg-res]')).toContainText('Гостей не найдено');
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await after(page);
  await expect(page.locator('[data-sg-res]')).toContainText('Гостей не найдено');
  await page.clock.install();
  await input.fill('Ан');
  await page.keyboard.press('Escape');
  await page.clock.fastForward(500);
  await expect(page.locator('#sb-find-guest')).toBeFocused();
});

test('старая ошибка шахматки не заменяет свежую вкладку броней', async ({ page }) => {
  const gate = Promise.withResolvers();
  await page.route(board, async r => { await gate.promise; await fail(r, 'Старые данные'); });
  const [req] = await Promise.all([page.waitForRequest(board), open(page)]);
  try { await tab(page, 'bookings'); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#bk-total')).toBeVisible();
  await expect(page.locator('#sb-retry')).toHaveCount(0);
});

test('успех и отказ чтения карточки не заменяют новый поисковый запрос на шахматке', async ({ page }) => {
  const guestUrl = '**/api/stays/guests/738';
  const search = '**/api/stays/guests?details=1*';
  await page.route(search, r => r.fulfill({ json: [{ id: 738, short: 'Серов' }] }));
  await page.route(guestUrl + '/prefs', r => r.fulfill({ json: [] }));
  await open(page);
  await click(page, '#sb-find-guest');
  const input = page.locator('#sg-q');
  for (const error of [true, false]) {
    const gate = Promise.withResolvers();
    const url = guestUrl + '/card';
    await page.route(url, async r => {
      await gate.promise;
      return error ? fail(r, 'Гость удалён') : r.fulfill({ json: { id: 738, last_name: 'Серов', links: [],
        fields: {}, preferences: {}, stays: [], special_dates: [] } });
    }, { times: 1 });
    await input.fill('Серов');
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-sg-guest="738"]')]);
    try { await input.clear(); } finally { gate.resolve(); }
    await (await req.response()).finished();
    await after(page);
    await expect(page.locator('[data-sg-res]')).toContainText('хотя бы два');
    await expect(page.locator('#drawer')).toBeHidden();
  }
});

test('повторное чтение из найденной карточки обновляет её только на той же шахматке', async ({ page }) => {
  const url = '**/api/stays/guests/738';
  const profile = { id: 738, editable: true, last_name: 'Серов', links: [], fields: {}, preferences: {}, stays: [], special_dates: [] };
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 738, short: 'Серов' }] }));
  await page.route(url + '/prefs', r => r.fulfill({ json: [] }));
  await page.route(url + '/card', r => r.fulfill({ json: profile }));
  await page.route(url, r => r.fulfill({ json: profile }));
  await open(page);
  await click(page, '#sb-find-guest');
  await page.locator('#sg-q').fill('Серов');
  await click(page, '[data-sg-guest="738"]');
  await click(page, '#gc-edit');
  await page.locator('#gf-last').fill('Седов');
  await page.route(url + '/card', r => r.fulfill({ json: { ...profile, last_name: 'Седов' } }));
  await click(page, '#modal [data-save]');
  await expect(page.locator('#drawer-title')).toHaveText('Седов');
});

test('переход к дню вне сетки снимает запрос подсветки и показывает предупреждение', async ({ page }) => {
  await open(page);
  await expect(page.locator('#stays-body .sb-grid')).toBeVisible();
  const remaining = await page.evaluate(async () => {
    const { staysState, staysFocusDay } = await import('/static/js/modules/stays.js');
    staysState.focusDay = '2099-12-01';
    staysFocusDay(document.querySelector('#stays-body'));
    return staysState.focusDay;
  });
  expect(remaining).toBeNull();
  await toast(page, 'День не входит в открытый месяц');
});

test('в скрытой вкладке шахматка находит день даже до расчёта ширины, неполный путь сохраняет известный узел', async ({ page }) => {
  await page.route('**/api/stays/fund/snapshot?*', r => r.fulfill({ json: {
    groups: [{ id: 1, title: 'Лес' }], units: [{ id: 23, path: [12, 1] }], categories: [], flags: [], kinds: [],
  } }));
  const group = await page.evaluate(async () => {
    const { staysFund } = await import('/static/js/modules/stays.js');
    return (await staysFund(true)).units[0].group;
  });
  expect(group).toBe(' / Лес');
  await open(page);
  await expect(page.locator('.sb-head [data-day]').first()).toBeVisible();
  await open(page, 'guests');
  const selected = await page.evaluate(async () => {
    const { staysState, staysFocusDay } = await import('/static/js/modules/stays.js');
    const body = document.querySelector('#stays-body');
    staysState.focusDay = body.querySelector('.sb-head [data-day]').dataset.day;
    staysFocusDay(body);
    return staysState.focusDay;
  });
  expect(selected).toBeNull();
});

test('изменение значения поля до события ввода отменяет печать и выгрузку прежней выборки', async ({ page }) => {
  await open(page);
  let requests = 0;
  await page.route('**/api/stays/board/units/export?*', r => { requests++; return fail(r, 'Устаревшая выгрузка'); });
  await page.locator('#sf-q').evaluate(field => { field.value = 'Серов'; });
  for (const button of ['#sb-board-pdf', '#sb-print']) {
    await click(page, '.sb-exports summary');
    await click(page, button);
  }
  await after(page);
  expect(requests).toBe(0);
  await expect(page.locator('#modal')).toBeHidden();
});
