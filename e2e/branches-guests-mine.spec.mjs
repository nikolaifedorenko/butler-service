import { expect, test } from './fixtures.mjs';
import { click, open, prepare, fail } from './visits.mjs';

const today = '**/api/stays/mine/today';
const profile = '**/api/stays/mine/guests/621';
const day = '2026-12-13';
const guest = { id: 621, guest_id: 621, name: 'Серов Иван', role: 'delegate', departing: true,
  preferences: {}, special_dates_soon: [] };
const booking = { reservation_id: 611, number: '', unit: null, status: 'confirmed', guests: [guest],
  check_in: '2026-12-10', check_out: '2026-12-15', departing: false,
  logistics: [{ date: null, description: 'Заказать трансфер' }, { date: '2026-12-15', time: '09:30', description: 'Автомобиль' }] };
const data = { date: day, reservations: [booking, { ...booking, reservation_id: 612, check_out: day, departing: true, logistics: [] }] };
const card = { ...guest, last_name: 'Серов', first_name: 'Иван', middle_name: '', fields: {}, links: [],
  special_dates: [], history: [] };
const select = (page, id) => click(page, '[data-mtab="' + id + '"]');
const roster = async page => {
  await page.route(today, r => r.fulfill({ json: data }));
  await open(page, 'mystays');
  await expect(page.locator('[data-mine-card="611"]')).toBeVisible();
};
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
test.beforeEach(async ({ page }) => { await prepare(page, 'ivanov'); });

test('выезд отдельного гостя и всей брони, события без даты и без времени', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(k => k !== 'stays.view'); });
  await roster(page);
  const first = page.locator('[data-mine-card="611"]');
  const second = page.locator('[data-mine-card="612"]');
  await expect(first.locator('h3')).toContainText('без объекта');
  await expect(first.locator('.mine-guest')).toContainText('выезд сегодня');
  await expect(first.locator('.mine-guest')).toContainText('delegate');
  await expect(second.locator('h3')).toContainText('выезд сегодня');
  await expect(second.locator('.mine-guest')).not.toContainText('выезд сегодня');
  await expect(first.locator('[data-mine-logistics] b')).toHaveText(['без даты', '15.12']);
  await click(page, '[data-mine-open="611"]');
  await expect(page.locator('#modal')).toContainText('Заказать трансфер. 09:30 Автомобиль');
  await expect(page.locator('#modal')).not.toContainText('undefined');
});

test('месяц показывает отсутствие и нагрузку вместе и отсекает брони за границами', async ({ page }) => {
  await roster(page);
  const base = await page.evaluate(async date => (await import('/static/js/modules/stays.js')).staysPos(date, 0), day);
  await page.route('**/api/stays/mine/month?*', r => r.fulfill({ json: {
    days: [day], limit: 1, absences: [day], load: [{ day, level: 'over', guests: 2, value: 2 }],
    rows: [{ unit_id: null, label: 'Без объекта', bars: [
      { reservation_id: 611, start_pos: base, end_pos: base + 1, status: 'tentative' },
      { reservation_id: 612, start_pos: base - 4, end_pos: base - 1 },
      { reservation_id: 613, start_pos: base + 2, end_pos: base + 3 },
    ] }],
  } }));
  await select(page, 'month');
  const cell = page.locator('[data-mine-load] [data-absent="1"]');
  await expect(cell).toHaveAttribute('title', /отсутствие по Графику/);
  await expect(cell.locator('.mm-abs')).toHaveText('О');
  await expect(cell.locator('.mm-over')).toHaveText('↑');
  await expect(page.locator('.mm-bar')).toHaveCount(1);
  await expect(page.locator('.mm-bar')).toContainText('бронь');
});

for (const error of [false, true]) {
  test('старое «Сегодня» не заменяет список гостей — ' + (error ? 'отказ' : 'успех'), async ({ page }) => {
    await roster(page);
    const gate = Promise.withResolvers();
    await page.route(today, async r => {
      await gate.promise;
      return error ? fail(r, 'Запоздавший отказ') : r.fulfill({ json: data });
    });
    await page.route('**/api/stays/mine/guests?*', r => r.fulfill({ json: { rows: [guest], total: 1 } }));
    const [req] = await Promise.all([page.waitForRequest(today), select(page, 'today')]);
    try {
      await select(page, 'guests');
      await expect(page.locator('#mg-total')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await settle(page);
    await expect(page.locator('#mg-result')).toContainText('Серов');
    await expect(page.locator('#mine-body')).not.toContainText('Запоздавший отказ');
  });
}

test('повторное открытие не дублирует запрос, отказ после смены вкладки не тревожит батлера', async ({ page }) => {
  await roster(page);
  const gate = Promise.withResolvers();
  let reads = 0;
  await page.route(profile, async r => { reads++; await gate.promise; await fail(r, 'Устаревший профиль'); });
  const person = page.locator('[data-mine-guest="621"]').first();
  const [req] = await Promise.all([page.waitForRequest(profile), person.click()]);
  try {
    await person.click();
    await select(page, 'guests');
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await settle(page);
  expect(reads).toBe(1);
  await expect(page.locator('#toast-host')).not.toContainText('Устаревший профиль');
});

test('режим чтения показывает отсутствие истории и номер брони при пустом обозначении', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(k => k !== 'stays.mine_guest_edit'); });
  await page.route(profile, r => r.fulfill({ json: card }), { times: 1 });
  await roster(page);
  const person = page.locator('[data-mine-guest="621"]').first();
  await person.click();
  await expect(page.locator('#mg-history')).toContainText('проживаний нет');
  await expect(page.locator('#mg-edit')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await page.route(profile, r => r.fulfill({ json: { ...card, history: [{ ...booking, status: 'pending_review', led: [] }] } }));
  await person.click();
  await expect(page.locator('#mg-history')).toContainText('#611');
  await expect(page.locator('#mg-history')).toContainText('pending_review');
});

test('запоздалый отказ редактора гостя не показывается после закрытия', async ({ page }) => {
  await page.route(profile, r => r.fulfill({ json: card }));
  await page.route('**/api/stays/mine/guests?*', r => r.fulfill({ json: { rows: [guest], total: 1 } }));
  await roster(page);
  await select(page, 'guests');
  const row = page.locator('[data-mine-grow]');
  await row.press('ArrowRight');
  await row.press('Enter');
  const url = '**/api/stays/guests/621';
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await fail(r, 'Отказ старой формы'); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#mg-edit')]);
  try { await page.keyboard.press('Escape'); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await settle(page);
  await expect(page.locator('#toast-host')).not.toContainText('Отказ старой формы');
});

test('запоздалая активация строки под диалогом не открывает вторую карточку', async ({ page }) => {
  let reads = 0;
  await page.route(profile, r => { reads++; return r.fulfill({ json: card }); });
  await roster(page);
  await page.evaluate(async () => {
    const { openModal } = await import('/static/js/core.js');
    openModal({ title: 'Проверка', background: document.querySelector('#app') });
  });
  await page.locator('[data-mine-guest="621"]').first().evaluate(button => button.click());
  await settle(page);
  await expect(page.locator('#modal')).toContainText('Проверка');
  expect(reads).toBe(0);
});

test('после сохранения и обновления списка фокус остаётся на выбранной пользователем вкладке', async ({ page }) => {
  await page.route(profile, r => r.fulfill({ json: card }));
  await page.route('**/api/stays/guests/621', r => r.fulfill({ json: { ...card, revision: 1 } }));
  await roster(page);
  await page.locator('[data-mine-guest="621"]').first().click();
  await click(page, '#mg-edit');
  await page.locator('#gf-note').fill('Встреча');
  const gate = Promise.withResolvers();
  await page.route(today, async r => { await gate.promise; await r.fulfill({ json: { ...data, reservations: [] } }); });
  const [req] = await Promise.all([page.waitForRequest(today), click(page, '#modal [data-save]')]);
  const tab = page.locator('[data-mtab=month]');
  try { await tab.focus(); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#mine-body')).toContainText('Сегодня гостей, которых вы ведёте, нет');
  await expect(tab).toBeFocused();
});
