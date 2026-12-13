import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './visits.mjs';

test.beforeEach(async ({ page }) => prepare(page));
const board = '**/api/stays/board/units?*';
const grid = '#view-stays .sb-grid';
const start = async page => {
  await open(page);
  await expect(page.locator(grid)).toBeVisible();
};
const filters = async page => {
  const toggle = page.locator('#view-stays .sf-toggle');
  if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
  return toggle;
};

test('Escape закрывает фильтры, удаление меток и общий сброс обновляют выборку', async ({ page }) => {
  await start(page);
  const toggle = await filters(page);
  await page.locator('#sf-esc').press('Escape');
  await expect(toggle).toBeFocused();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  for (const id of ['#sf-esc', '#sf-special']) {
    await filters(page);
    await Promise.all([page.waitForResponse(board), click(page, id)]);
    await filters(page);
    await Promise.all([page.waitForResponse(board), click(page, '#sf-options .chip-x')]);
    await expect(page.locator(id)).not.toBeChecked();
  }
  await filters(page);
  await page.route(board, async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, units: [], bars: [] } });
  }, { times: 1 });
  await click(page, '#sf-esc');
  await page.locator('#view-stays').getByRole('button', { name: 'Сбросить фильтры' }).click();
  await expect(page.locator('#sf-q')).toBeFocused();
  await expect(page.locator(grid + ' [data-unit-row]').first()).toBeVisible();
});

test('сортировка по этажу и категории учитывает порядок и оставляет пустые этажи в конце', async ({ page }) => {
  await page.route(board, async r => {
    const data = await (await r.fetch()).json();
    data.units = data.units.slice(0, 3).map((u, i) => ({ ...u, floor: ['10', '2', ''][i] }));
    await r.fulfill({ json: data });
  });
  const [res] = await Promise.all([page.waitForResponse(board), start(page)]);
  const ids = (await res.json()).units.map(u => String(u.unit_id));
  await filters(page);
  await page.locator('#sb-grouped').uncheck();
  await page.locator('#sb-sort').selectOption('category');
  const rows = () => page.locator(grid + ' [data-unit-row]').evaluateAll(nodes => nodes.map(n => n.dataset.unitRow));
  expect((await rows()).sort()).toEqual([...ids].sort());
  await page.locator('#sb-sort').selectOption('floor');
  expect(await rows()).toEqual([ids[1], ids[0], ids[2]]);
});

test('быстрый поиск возвращается к результатам после отказа карточки', async ({ page }) => {
  await start(page);
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 718, name: 'Волков' }] }));
  await page.route('**/api/stays/guests/718/card', r => fail(r, 'Ошибка чтения'));
  await click(page, '#sb-find-guest');
  await page.locator('#sg-q').fill('Волков');
  await click(page, '[data-sg-guest="718"]');
  await expect(page.locator('[data-sg-res]')).toContainText('Карточка гостя не открылась');
  await page.getByRole('button', { name: 'Вернуться к результатам' }).click();
  await expect(page.locator('[data-sg-guest="718"]')).toBeVisible();
});

test('нераспределённая бронь в режиме занятости не предлагает открыть карточку', async ({ page }) => {
  await page.route(board, async route => {
    const data = await (await route.fetch()).json();
    const bar = { reservation_id: 919, unit_id: null, start: '2026-12-04', end: '2026-12-08', overbooked: true };
    await route.fulfill({ json: { ...data, visibility: 'occupancy', bars: [bar] } });
  });
  await start(page);
  const row = page.locator('.sb-unassigned');
  await expect(row).toContainText('овербукинг');
  await expect(row).toHaveJSProperty('tabIndex', -1);
  await expect(row.getByRole('button')).toHaveCount(0);
});

test('не распределённая бронь открывается, отказы редактора и профиля видны', async ({ page }) => {
  const booking = { id: 917, reservation_id: 917, number: 'A-917', unit_id: null, start: '2026-12-04', end: '2026-12-08' };
  await page.route(board, async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, bars: [booking] } });
  });
  const path = '**/api/stays/reservations/917/';
  await page.route(path + 'card', r => r.fulfill({ json: { ...booking, check_in: booking.start, check_out: booking.end,
    status: 'confirmed', segments: [], occupants: [{ guest_id: 718, guest: 'Волков', role: 'main', date_from: booking.start, date_to: booking.end }] } }));
  await page.route(path + 'history', r => r.fulfill({ json: [] }));
  await page.route(path + 'edit-lease', r => r.request().method() === 'GET' ? r.fulfill({ json: { editor: null } }) : fail(r, 'Отказ редактора'));
  await start(page);
  const unassigned = page.locator('.sb-unassigned[data-bar="917"]');
  const button = unassigned.getByRole('button', { name: /A-917/ });
  await expect(button).toBeVisible();
  await button.press('Enter');
  await expect(page.getByRole('dialog', { name: 'Бронь A-917' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(button).toBeFocused();
  await unassigned.click();
  const family = '**/api/stays/guests/718/family';
  await page.route(family, r => r.fulfill({ json: { people: [{ id: 718, name: 'Волков' }], kin: [], links: [] } }));
  await page.route(family, r => r.fulfill({ json: {} }), { times: 1 });
  await click(page, '[data-family="718"]');
  const tree = page.locator('[data-family-box="718"]');
  await expect(tree).toContainText('Некорректные данные семейного дерева');
  await click(page, '[data-family="718"]');
  await click(page, '[data-family="718"]');
  await expect(tree).toHaveAttribute('data-loaded', '1');
  await click(page, '#rc-edit');
  await toast(page, 'Отказ редактора');
  await page.route('**/api/stays/guests/718/card', r => fail(r, 'Ошибка профиля'));
  await click(page, '[data-guest-card="718"]');
  await toast(page, 'Ошибка профиля');
});

test('отказ открытия полосы бронирования не оставляет пустое окно', async ({ page }) => {
  await start(page);
  await page.route('**/api/stays/reservations/*/card', r => fail(r, 'Карточка недоступна'));
  await page.locator(grid + ' [data-bar]').first().click();
  await toast(page, 'Карточка недоступна');
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('на телефоне плавающая кнопка открывает новую бронь', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 812 });
  await start(page);
  await click(page, '#sb-new-fab');
  await expect(page.locator('#rf-note')).toBeAttached();
});
