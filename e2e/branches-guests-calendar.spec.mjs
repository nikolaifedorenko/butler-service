import { expect, test } from './fixtures.mjs';
import { click, open, prepare, fail, toast } from './visits.mjs';

const url = '**/api/stays/guest-events?*';
const day = '2026-12-10';
const filters = { guest_details: true, vip_codes: [] };
const people = [
  { guest_id: 1, name: 'Серов', status: 'arrival', vip_code: '03', reservation_id: 789 },
  { guest_id: 2, name: 'Петров', status: 'none', special: true },
  { guest_id: 3, name: 'Михайлов', status: 'pending_review' },
];
const data = { month: '2026-12-01', today: day, filters,
  events: people.map(person => ({ id: 'birthday:' + person.guest_id, date: day, kind: 'birthday',
    title: 'День рождения', people: [person] })) };
const selected = '[data-ge-date="' + day + '"]';
test.beforeEach(async ({ page }) => {
  await prepare(page);
  await page.route(url, r => r.fulfill({ json: data }));
});

test('несколько событий на день, раздельные отметки VIP и особого гостя, клавиши с модификатором', async ({ page }) => {
  await page.evaluate(async () => (await import('/static/js/modules/guest_events.js')).openGuestEventsAt('не дата'));
  await expect(page.locator('#view-today')).toBeVisible();
  await open(page, 'guestevents');
  const button = page.locator(selected);
  await expect(button).toHaveAccessibleName(/3 события/);
  await expect(page.locator('#view-guestevents')).toContainText('Сведения о брони недоступны');
  await expect(page.locator('.ge-overflow')).toHaveText('Ещё 1');
  await expect(page.locator('.ge-person-meta')).toHaveText(['VIP 03', 'Особый гость']);
  await button.press('Control+ArrowRight');
  await button.press('a');
  await expect(button).toHaveAttribute('aria-pressed', 'true');
  await page.locator('.ge-filters summary').press('Escape');
  await expect(page.locator('.ge-filters')).not.toHaveAttribute('open', '');
  await page.route('**/api/stays/reservations/789/card', r => fail(r, 'Отказ'));
  await click(page, '[data-ge-booking="1"]');
  await toast(page, 'Не удалось открыть бронь');
});

test('отказ после смены дня не показывает ошибку прежней карточки', async ({ page }) => {
  await open(page, 'guestevents');
  const gate = Promise.withResolvers();
  const card = '**/api/stays/guests/1/card';
  await page.route(card, async r => { await gate.promise; await fail(r, 'Нет доступа'); });
  const [req] = await Promise.all([page.waitForRequest(card), click(page, '[data-ge-guest="1"]')]);
  try { await page.locator(selected).press('ArrowRight'); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('[data-ge-date="2026-12-11"]')).toBeFocused();
  await expect(page.locator('#toast-host')).not.toContainText('Не удалось открыть карточку');
});

test('устаревший отказ фильтра не перечёркивает более свежий результат', async ({ page }) => {
  await open(page, 'guestevents');
  await expect(page.locator('.ge-overflow')).toBeVisible();
  await click(page, '.ge-filters summary');
  const kind = page.locator('#ge-filter-panel select');
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await fail(r, 'Устаревший запрос'); }, { times: 1 });
  try {
    await Promise.all([page.waitForRequest(url), kind.selectOption('birthday')]);
    await kind.selectOption('');
    await expect(page.locator('.ge-overflow')).toBeVisible();
  } finally { gate.resolve(); }
  await expect(page.locator('[data-ge-retry]')).toHaveCount(0);
});

test('календарь под диалогом не открывает карточку по отложенной активации', async ({ page }) => {
  let reads = 0;
  await page.route('**/api/stays/guests/1/card', r => { reads++; return fail(r, 'Лишний вызов'); });
  await open(page, 'guestevents');
  const trigger = page.locator('[data-ge-guest="1"]');
  await expect(trigger).toBeVisible();
  await trigger.evaluate(async button => {
    const { openModal } = await import('/static/js/core.js');
    openModal({ title: 'Проверка', background: document.querySelector('#app') });
    button.click();
  });
  await expect(page.locator('#modal')).toContainText('Проверка');
  await page.keyboard.press('Escape');
  await expect(trigger).toBeVisible();
  expect(reads).toBe(0);
});

test('ответ нового месяца после ухода с экрана не перерисовывает календарь', async ({ page }) => {
  await open(page, 'guestevents');
  await expect(page.locator(selected)).toHaveAccessibleName(/3 события/);
  const gate = Promise.withResolvers();
  const next = u => u.pathname === '/api/stays/guest-events' && u.searchParams.get('month') === '2027-01-01';
  await page.route(next, async route => {
    await gate.promise;
    await route.fulfill({ json: { ...data, month: '2027-01-01', events: [] } });
  });
  const grid = page.locator('#view-guestevents [role="grid"]');
  const reply = page.waitForResponse(response => next(new URL(response.url())));
  try {
    await Promise.all([page.waitForRequest(request => next(new URL(request.url()))), page.locator(selected).press('PageDown')]);
    await expect(grid).toHaveAttribute('aria-busy', 'true');
    await open(page, 'today');
    await expect(page.locator('#view-today')).toBeVisible();
  } finally {
    gate.resolve();
  }
  await (await reply).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(grid).toHaveAttribute('aria-busy', 'true');
  await expect(page.locator('#view-today')).toBeVisible();
});
