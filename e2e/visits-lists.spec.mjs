import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './visits.mjs';

const guests = '**/api/stays/guests/list?*';
const mine = '**/api/stays/mine/guests?*';
const guest = { id: 751, guest_id: 751, name: 'Серов', stays: 2 };
const second = { ...guest, id: 752, guest_id: 752, name: 'Петров' };
const show = async (page, own) => {
  await open(page, own ? 'mystays' : 'guests');
  if (own) await click(page, '[data-mtab=guests]');
};

for (const own of [false, true]) {
  const url = own ? mine : guests;
  const prefix = own ? '#mg-' : '#gl-';
  test('повтор догрузки после отказа — ' + (own ? 'мои гости' : 'справочник'), async ({ page }) => {
    await prepare(page, own ? 'ivanov' : 'admin');
    let refused = false;
    await page.route(url, r => {
      const offset = new URL(r.request().url()).searchParams.get('offset');
      if (offset === '1' && !refused) { refused = true; return fail(r, 'Ошибка продолжения'); }
      return r.fulfill({ json: { rows: [offset === '1' ? second : guest], total: 2 } });
    });
    await show(page, own);
    const more = page.locator(prefix + 'more');
    await more.click();
    await toast(page, 'Ошибка продолжения');
    await expect(more).toBeEnabled();
    await more.click();
    await expect(page.locator(prefix + 'result')).toContainText('Серов');
    await expect(page.locator(prefix + 'result')).toContainText('Петров');
    await expect(more).toBeHidden();
  });
}

test('поздний ответ фильтра не подменяет строки при догрузке', async ({ page }) => {
  await prepare(page);
  const gate = Promise.withResolvers();
  const late = r => r.url().includes('/guests/list?') && r.url().includes('special=true');
  await page.route(guests, async r => {
    if (late(r.request())) {
      await gate.promise;
      return r.fulfill({ json: { rows: [{ ...guest, name: 'Устаревший' }], total: 1 } });
    }
    const next = r.request().url().includes('offset=1');
    return r.fulfill({ json: { rows: [next ? second : guest], total: 2 } });
  });
  await open(page, 'guests');
  await expect(page.locator('#gl-more')).toBeVisible();
  try {
    await Promise.all([page.waitForRequest(late), click(page, '#gl-special')]);
    await Promise.all([page.waitForResponse(guests), click(page, '#gl-special')]);
  } finally {
    const done = page.waitForResponse(late);
    gate.resolve();
    await (await done).finished();
  }
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await click(page, '#gl-more');
  await expect(page.locator('#gl-result')).toContainText('Петров');
  await expect(page.locator('#gl-result')).toContainText('Серов');
});

test('сравнение дублей не позволяет поменять основную карточку во время проверки', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [guest, second], total: 2 } }));
  await open(page, 'guests');
  await click(page, '[data-gl-pick="751"]');
  await click(page, '[data-gl-pick="752"]');
  await click(page, '#gl-merge');
  const url = '**/api/stays/guests/merge?preview=1';
  const gate = Promise.withResolvers();
  await page.route(url, async r => {
    await gate.promise;
    await r.fulfill({ json: { moves: { reservations: [], links: [{ name: 'Ольга', kind: 'spouse', former: true, result: 'move' }],
      preferences: [], special_dates: [], profile: ['phone'], fields: ['Встреча'] } } });
  });
  const keep = page.locator('[name=gm-keep]').last();
  try {
    await Promise.all([page.waitForRequest(url), click(page, '#gm-preview')]);
    await expect(keep).toBeDisabled();
  } finally { gate.resolve(); }
  await expect(page.locator('#gm-out')).toContainText('Ольга');
  await expect(page.locator('#gm-out')).toContainText('Встреча');
  await keep.check();
  await expect(page.locator('#gm-out')).toBeEmpty();
  await page.route(url, r => fail(r, 'Отказ проверки'));
  await click(page, '#gm-preview');
  await expect(page.locator('#gm-out')).toContainText('Отказ проверки');
  await page.route('**/api/stays/guests/merge', r => fail(r, 'Отказ объединения'));
  await click(page, '#modal [data-save]');
  await toast(page, 'Отказ объединения');
  await expect(keep).toBeEnabled();
});

test('даты проживания, сортировка и открытие гостя клавиатурой', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [guest], total: 1 } }));
  await page.route(guests, r => fail(r, 'Ошибка списка'), { times: 1 });
  await open(page, 'guests');
  await expect(page.locator('#gl-result')).toContainText('Ошибка списка');
  await page.locator('#gl-to').fill('2026-01-01');
  await expect(page.locator('#gl-total')).toBeVisible();
  const [req] = await Promise.all([page.waitForRequest(guests), page.locator('#gl-from').fill('2026-02-02')]);
  expect(new URL(req.url()).searchParams.get('stayed_to')).toBe('2026-02-02');
  await expect(page.locator('#gl-to')).toHaveValue('2026-02-02');
  for (const dir of ['asc', 'desc']) {
    const [sort] = await Promise.all([page.waitForRequest(guests), click(page, '[data-gl-sort=last_stay]')]);
    expect(Object.fromEntries(new URL(sort.url()).searchParams)).toMatchObject({ sort: 'last_stay', dir });
  }
  await page.route('**/api/stays/guests/751/card', r => fail(r, 'Нет карточки'));
  await page.locator('[data-gl-row="751"]').press('Enter');
  await toast(page, 'Нет карточки');
});

test('даты и дополнительные поля своего гостя, отказы чтения и правки', async ({ page }) => {
  await prepare(page, 'ivanov');
  const data = await (await page.request.get('/api/stays/mine/today')).json();
  const person = data.reservations.find(r => r.guests.length).guests[0];
  const id = person.guest_id;
  person.special_dates_soon = [{ date: '2026-12-20', what: 'Премьера' }];
  await page.route('**/api/stays/mine/today', r => r.fulfill({ json: data }));
  const profile = '**/api/stays/mine/guests/' + id;
  await page.route(profile, async r => {
    const g = await (await r.fetch()).json();
    await r.fulfill({ json: { ...g, special_dates: person.special_dates_soon, fields: { meal: 'Без соли' } } });
  });
  await page.route(profile, r => fail(r, 'Профиль недоступен'), { times: 1 });
  await open(page, 'mystays');
  await expect(page.locator('[data-mine-soon]').first()).toContainText('Премьера');
  await page.locator('[data-mine-guest="' + id + '"]').first().click();
  await toast(page, 'Профиль недоступен');
  await page.route(mine, r => r.fulfill({ json: { rows: [person], total: 1 } }));
  await page.route(mine, r => fail(r, 'Ошибка поиска'), { times: 1 });
  await click(page, '[data-mtab=guests]');
  await expect(page.locator('#mg-result')).toContainText('Ошибка поиска');
  await page.locator('#mg-q').fill(person.name);
  await page.locator('[data-mine-grow]').press('Space');
  await expect(page.locator('#modal')).toContainText('Без соли');
  await expect(page.locator('#modal')).toContainText('Премьера');
  await page.route('**/api/stays/guests/' + id, r => fail(r, 'Ошибка редактирования'));
  await click(page, '#mg-edit');
  await toast(page, 'Ошибка редактирования');
});

test('при утрате прав открытые разделы гостей перестают показывать данные', async ({ page }) => {
  await prepare(page);
  for (const [view, label] of [['guests', 'Раздел недоступен'], ['guestevents', 'Календарь событий недоступен']]) {
    await open(page, view);
    await page.locator(view === 'guests' ? '#gl-total' : '.ge-day').first().waitFor();
    await page.evaluate(async v => {
      const { MODULE_VIEWS } = await import('/static/js/registry.js');
      const permissions = window.state.perms;
      try {
        window.state.perms = [];
        await MODULE_VIEWS[v]();
      } finally { window.state.perms = permissions; }
    }, view);
    await expect(page.locator('#view-' + view)).toContainText(label);
  }
});

test('полная карточка гостя показывает значение дополнительного поля без заголовка в справочнике', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/stays/guests/*/card', async route => {
    const card = await (await route.fetch()).json();
    await route.fulfill({ json: { ...card, fields: { previous_meal: 'Без соли' } } });
  });
  await open(page, 'guests');
  await page.locator('[data-gl-row]').first().press('Enter');
  const drawer = page.locator('#drawer');
  await expect(drawer.getByRole('heading', { name: 'Дополнительно' })).toBeVisible();
  await expect(drawer).toContainText('previous_meal: Без соли');
});
