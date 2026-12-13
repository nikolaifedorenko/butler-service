import { expect, test } from './fixtures.mjs';
import { click, open, prepare, fail } from './visits.mjs';

const guests = '**/api/stays/guests/list?*';
const mine = '**/api/stays/mine/guests?*';
const row = { id: 837, guest_id: 837, name: 'Иванов', stays: 1 };
const other = { ...row, id: 838, guest_id: 838, name: 'Серов' };
const finish = async req => { await (await req.response()).finished(); };
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

for (const own of [false, true]) {
  test('смена поиска во время догрузки и запоздавшие ответы — ' + (own ? 'свои гости' : 'справочник'), async ({ page }) => {
    await prepare(page, own ? 'ivanov' : 'admin');
    const url = own ? mine : guests;
    const id = own ? '#mg-' : '#gl-';
    await page.route(url, r => r.fulfill({ json: { rows: [row], total: 2 } }));
    await open(page, own ? 'mystays' : 'guests');
    if (own) await click(page, '[data-mtab=guests]');
    const more = page.locator(id + 'more');
    const input = page.locator(id + 'q');
    let step = 0;
    for (const mode of ['more', 'search']) {
      for (const error of [false, true]) {
        await expect(more).toBeEnabled();
        const gate = Promise.withResolvers();
        await page.route(url, async r => {
          await gate.promise;
          return error ? fail(r, 'Уже неактуально') : r.fulfill({ json: { rows: [other], total: 1 } });
        }, { times: 1 });
        const search = () => input.fill('Иванов ' + ++step);
        const [req] = await Promise.all([page.waitForRequest(url), mode === 'more' ? more.click() : search()]);
        try {
          if (mode === 'search') await more.click();
          await Promise.all([page.waitForResponse(url), search()]);
        } finally { gate.resolve(); }
        await finish(req);
        await settle(page);
        await expect(page.locator(id + 'result')).toContainText('Иванов');
        await expect(page.locator(id + 'result')).not.toContainText('Серов');
        await expect(page.locator('#toast-host')).not.toContainText('Уже неактуально');
      }
    }
  });
}

test('без права объединения доступны поиск своих гостей и создание', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [row] }));
  await page.keyboard.press('Control+k');
  const [req] = await Promise.all([page.waitForRequest('**/api/stays/guests?details=1*'), page.locator('#palette-q').fill('Иванов')]);
  expect(new URL(req.url()).searchParams.get('mine')).toBe('1');
  await page.keyboard.press('Escape');
  await page.evaluate(() => window.state.perms.push('stays.guests'));
  await page.route(guests, r => r.fulfill({ json: { rows: [], total: 0 } }));
  await open(page, 'guests');
  await expect(page.locator('#gl-result')).toContainText('Гостей по фильтру нет');
  await expect(page.locator('#gl-merge')).toHaveCount(0);
  await expect(page.locator('#gl-new')).toBeVisible();
});

test('редактор без доступа к списку создаёт профиль без автоматического ведения', async ({ page }) => {
  await prepare(page);
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(key => key !== 'stays.guests'); });
  await open(page, 'guests');
  await expect(page.locator('#view-guests')).toContainText('последующего добавления в бронь');
  await expect(page.locator('#gl-new')).toBeVisible();
});

test('выбранные дубли переживают переход в другой раздел и проверку общих броней', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [row, other], total: 2 } }));
  await open(page, 'guests');
  await page.locator('#gl-from').fill('2026-10-01');
  for (const dir of ['desc', 'asc']) {
    const [res] = await Promise.all([page.waitForResponse(r => new URL(r.url()).searchParams.get('dir') === dir
      && r.url().includes('/guests/list?')), click(page, '[data-gl-sort=name]')]);
    expect(res.ok()).toBe(true);
  }
  const first = page.locator('[data-gl-pick="837"]');
  await first.check();
  await first.uncheck();
  await expect(page.locator('#gl-merge')).toBeDisabled();
  await first.check();
  await click(page, '[data-gl-pick="838"]');
  await open(page, 'today');
  await page.route(guests, r => r.fulfill({ json: { rows: [], total: 0 } }));
  await open(page, 'guests');
  await expect(page.locator('#gl-result')).toContainText('Гостей по фильтру нет');
  await click(page, '#gl-merge');
  await expect(page.locator('#modal')).toContainText('#837');
  const path = '**/api/stays/guests/merge?preview=1';
  await page.route(path, r => r.fulfill({ json: {
    overbook_refused: 'Переполнение фонда', moves: { reservations: [{ id: 41, shared: true }],
      links: [{ name: 'Мария', kind: 'parent', result: 'move' }, { name: 'Леонид', kind: 'partner', result: 'move' },
        { name: 'Дарья', kind: 'guardian', result: 'move' },
        { name: 'Иван', kind: 'guardian', former: true, result: 'move' }],
      preferences: [], special_dates: [], profile: ['phone', 'language'], fields: [], coverage: 2, tasks: 3 },
  } }));
  await click(page, '#gm-preview');
  for (const label of ['#41', 'останется один гость', 'родитель — ребёнок', 'партнёр', 'Дарья · guardian', 'Иван · бывшая связь (guardian)', 'language', 'гостем: 2', 'гостя: 3', 'Переполнение фонда']) {
    await expect(page.locator('#gm-out')).toContainText(label);
  }
});

test('переключение раздела не показывает ошибку старого профиля', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [row], total: 1 } }));
  await open(page, 'guests');
  const gate = Promise.withResolvers();
  const card = '**/api/stays/guests/837/card';
  await page.route(card, async r => { await gate.promise; await fail(r, 'Карточка уже закрыта'); });
  const tr = page.locator('[data-gl-row="837"]');
  await tr.press('ArrowRight');
  const [req] = await Promise.all([page.waitForRequest(card), tr.press('Space')]);
  try { await open(page, 'today'); } finally { gate.resolve(); }
  await finish(req);
  await settle(page);
  await expect(page.locator('#toast-host')).not.toContainText('Карточка уже закрыта');
});

test('возврат из дерева после смены списка фокусирует поиск вместо исчезнувшей строки', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [row], total: 1 } }));
  const item = '**/api/stays/guests/837';
  await page.route(item + '/card', r => r.fulfill({ json: {
    ...row, last_name: row.name, editable: false, preferences: {}, special_dates: [], fields: {}, links: [], stays: [],
  } }));
  await page.route(item + '/prefs', r => r.fulfill({ json: [] }));
  await page.route(item + '/family', r => r.fulfill({ json: { people: [row], links: [], kin: [], parents: [] } }));
  await open(page, 'guests');
  await expect(page.locator('[data-gl-row="837"]')).toBeVisible();
  const gate = Promise.withResolvers();
  await page.route(guests, async r => { await gate.promise; await r.fulfill({ json: { rows: [other], total: 1 } }); });
  const [req] = await Promise.all([page.waitForRequest(guests), page.locator('#gl-q').fill(other.name)]);
  try {
    await click(page, '[data-gl-row="837"]');
    await expect(page.locator('[data-gc-family-edit]')).toHaveCount(0);
    await click(page, '[data-gc-family-open]');
    await expect(page.locator('[data-family-person="837"]')).toBeVisible();
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('[data-gl-row="838"]')).toHaveCount(1);
  await page.getByRole('button', { name: /К списку гостей/ }).click();
  await expect(page.locator('#gl-q')).toBeFocused();
});

test('запоздалое объединение гостей не закрывает следующий профиль', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [row, other], total: 2 } }));
  await open(page, 'guests');
  await click(page, '[data-gl-pick="837"]');
  await click(page, '[data-gl-pick="838"]');
  await click(page, '#gl-merge');
  const gate = Promise.withResolvers();
  const url = '**/api/stays/guests/merge';
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { ok: true } }); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  try {
    await page.keyboard.press('Escape');
    await page.locator('#gl-new').press('Enter');
    await page.locator('#gf-last').fill('Орлов');
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('#toast-host')).toContainText('Гости объединены');
  await expect(page.locator('#gf-last')).toHaveValue('Орлов');
  await expect(page.locator('#gl-merge')).toBeDisabled();
});

test('после объединения гостей форма закрывается, повторный выбор начинается с нуля', async ({ page }) => {
  await prepare(page);
  await page.route(guests, r => r.fulfill({ json: { rows: [row, other], total: 2 } }));
  await open(page, 'guests');
  await click(page, '[data-gl-pick="837"]');
  await click(page, '[data-gl-pick="838"]');
  await click(page, '#gl-merge');
  await page.route('**/api/stays/guests/merge', r => r.fulfill({ json: { ok: true } }));
  await page.route(guests, r => r.fulfill({ json: { rows: [row], total: 1 } }));
  await click(page, '#modal [data-save]');
  await expect(page.locator('#gm-preview')).toHaveCount(0);
  await expect(page.locator('[data-gl-row="838"]')).toHaveCount(0);
  await expect(page.locator('[data-gl-pick="837"]')).not.toBeChecked();
  await expect(page.locator('#gl-merge')).toBeDisabled();
});

test('при отзыве права на справочник поиск из прежнего поля не отправляет запрос', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.evaluate(() => window.state.perms.push('stays.guests'));
  const queries = [];
  await page.route(guests, r => {
    queries.push(new URL(r.request().url()).searchParams.get('q'));
    return r.fulfill({ json: { rows: [row], total: 1 } });
  });
  await open(page, 'guests');
  await expect(page.locator('[data-gl-row="837"]')).toBeVisible();
  await expect(page.locator('[data-gl-pick]')).toHaveCount(0);
  await page.clock.install();
  await page.locator('#gl-q').fill('Иванов');
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(key => key !== 'stays.guests'); });
  await open(page, 'guests');
  await expect(page.locator('#gl-q')).toHaveCount(0);
  await page.clock.fastForward(500);
  await expect(page.locator('#gl-new')).toBeVisible();
  expect(queries).toEqual([null]);
});
