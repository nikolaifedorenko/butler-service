import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const night = '**/api/night/';
const zone = { id: 61, name: 'Резерв', sort_order: 7, active: false, items_total: 1, areas_total: 0 };
const service = { id: 72, name: 'Клининг', active: false, chat_ids: [], sort_order: 9 };
const item = { id: 83, text: 'Коридор', sort_order: 71, service_id: 72, service_name: 'Клининг', active: true };
const area = { id: 94, name: 'Лифт', zone_id: null, zone_name: '', category: '', sort_order: 4, active: false, items: [item] };
const click = (page, selector) => page.locator(selector).click();
const clear = (page, selector) => page.locator(selector).clear();
const modal = '#modal [data-ok]';
async function setup(page, empty = false) {
  await login(page, 'admin');
  await page.route(night + '**', r => {
    const req = r.request();
    const path = new URL(req.url()).pathname.slice('/api/night/'.length);
    if (req.method() !== 'GET') return r.fulfill({ json: { id: 97, created: 1 } });
    const data = {
      zones: { zones: [zone] }, areas: { areas: [area] }, services: { services: [service] },
      'zones/61/items': { zone, items: [item], areas: [] },
    };
    return r.fulfill({ json: { can_edit: true, ...(empty ? {} : data[path]) } });
  });
  await page.goto('/#/settings/night');
  await expect(page.locator('#da-zone')).toBeVisible();
}
const payload = (page, path, clickOn, method = 'POST') => Promise.all([
  page.waitForRequest(r => r.method() === method && new URL(r.url()).pathname === '/api/night/' + path),
  click(page, clickOn),
]).then(([r]) => r.postDataJSON());

test('при неполной загрузке справочников ночного обхода остаются доступными формы создания', async ({ page }) => {
  await setup(page, true);
  await click(page, '[data-dtab=services]');
  await expect(page.locator('#dict-host')).toContainText('Служб нет');
  await page.locator('#ns-name').fill('Приём');
  await clear(page, '#ns-order');
  expect(await payload(page, 'services', '#ns-add')).toMatchObject({ sort_order: 100, name: 'Приём' });
});

test('новые объекты без зоны и серия с пустыми полями сохраняют значения по умолчанию', async ({ page }) => {
  await setup(page);
  await page.locator('#da-name').fill('Лифт');
  await page.locator('#da-new-zone').selectOption('');
  await clear(page, '#da-order');
  expect(await payload(page, 'areas', '#da-add')).toMatchObject({ category: '', zone_id: null, sort_order: 100 });
  await expect(page.locator('#toast-host')).toContainText('добавлен');

  await page.locator('#db-zone').selectOption('');
  await clear(page, '#db-start');
  await clear(page, '#db-count');
  expect(await payload(page, 'areas/bulk', '#db-add')).toMatchObject({ category: '', zone_id: null, count: 1, start: 1 });
});

test('отключённые зоны и объекты можно править без назначения новой зоны', async ({ page }) => {
  await setup(page);
  await expect(page.locator('[data-dz="61"]')).toContainText('отключена');
  await page.locator('#da-zone').selectOption('');
  await expect(page.locator('#dict-host')).toContainText('отключён');
  await click(page, '[data-aedit="94"]');
  await clear(page, '#ae-order');
  expect(await payload(page, 'areas/94', modal, 'PUT')).toMatchObject({ category: '', zone_id: null, sort_order: 100 });
  await expect(page.locator('#toast-host')).toContainText('Сохранено');
  await click(page, '[data-zedit="61"]');
  await clear(page, '#ze-order');
  expect(await payload(page, 'zones/61', modal, 'PUT')).toMatchObject({ sort_order: 100 });
});

test('собственный пункт без зоны показывает службу и позволяет убрать её привязку', async ({ page }) => {
  await setup(page);
  await page.locator('#da-zone').selectOption('');
  await click(page, '[data-aitems="94"]');
  await expect(page.locator('#modal')).toContainText('Клининг');
  await click(page, '[data-it-edit="83"]');
  await expect(page.locator('#ie-service')).toHaveValue('72');
  await page.locator('#ie-service').selectOption('');
  await clear(page, '#ie-order');
  expect(await payload(page, 'items/83', modal, 'PUT')).toMatchObject({ service_id: null, sort_order: 100 });
});

test('отключённая служба без каналов не предлагает повторного отключения', async ({ page }) => {
  await setup(page);
  await page.route('**/api/notify/chats', r => r.fulfill({ json: { chats: [] } }));
  await click(page, '[data-dtab=services]');
  await expect(page.locator('#dict-host')).toContainText('каналы не выбраны');
  await expect(page.locator('[data-sdel="72"]')).toHaveCount(0);
  await click(page, '[data-sedit="72"]');
  await clear(page, '#sv-order');
  expect(await payload(page, 'services/72', modal, 'PUT')).toMatchObject({ sort_order: 100, chat_ids: [] });
});

test('для пустого чек-листа можно добавить первый собственный пункт без ответственного', async ({ page }) => {
  await setup(page);
  await page.locator('#da-zone').selectOption('');
  await expect(page.locator('[data-aitems="94"]')).toBeVisible();
  await page.route(night + 'areas', r => r.fulfill({ json: { can_edit: true, areas: [{ ...area, items: [] }] } }));
  await page.route(night + 'services', r => r.fulfill({ json: {} }));
  await click(page, '[data-aitems="94"]');
  await expect(page.locator('#modal')).toContainText('Своих пунктов нет');
  await page.locator('#it-text').fill('Пол');
  await clear(page, '#it-order');
  expect(await payload(page, 'areas/94/items', '#it-add')).toMatchObject({ sort_order: 100, service_id: null });
  await expect(page.locator('#toast-host')).toContainText('Пункт добавлен');
});

test('новая зона и пункт её шаблона получают стандартный порядок', async ({ page }) => {
  await setup(page);
  await page.locator('#nz-name').fill('Бассейн');
  await clear(page, '#nz-order');
  expect(await payload(page, 'zones', '#nz-add')).toMatchObject({ sort_order: 100 });
  await expect(page.locator('#toast-host')).toContainText('Бассейн');
  await click(page, '[data-dtab=items]');
  await page.locator('#di-text').fill('Пол');
  await clear(page, '#di-order');
  expect(await payload(page, 'zones/61/items', '#di-add')).toMatchObject({ sort_order: 100 });
  await expect(page.locator('#toast-host')).toContainText('Пункт добавлен');
  await click(page, '[data-ziedit="83"]');
  await clear(page, '#zi-order');
  expect(await payload(page, 'zone-items/83', modal, 'PUT')).toMatchObject({ sort_order: 100 });
});

test('неполный ответ справочника парковок не оставляет пустой экран', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/cars', r => r.fulfill({ json: {} }));
  await page.route('**/api/cars/locations', r => r.fulfill({ json: {} }));
  await page.goto('/#/settings/cars');
  await expect(page.locator('#view-settings')).toContainText('Парк пуст');
});

test('отключение объекта и пункта без открытых смен не обещает пересборку отчётов', async ({ page }) => {
  await setup(page);
  await page.locator('#da-zone').selectOption('');
  await click(page, '[data-adel="94"]');
  await click(page, '#modal [data-yes]');
  await expect(page.locator('#toast-host')).toContainText('Объект отключён');
  await page.route(night + 'zones/61/items', r => r.fulfill({ json: { zone, items: [item] } }));
  await click(page, '[data-acheck="94"]');
  await click(page, '[data-zidel="83"]');
  await click(page, '#modal [data-yes]');
  await expect(page.locator('#toast-host')).toContainText('Пункт удалён');
  await expect(page.locator('#toast-host')).not.toContainText('убрано');
});

test('удаление местной привязки службы возвращает её к шаблону', async ({ page }) => {
  await setup(page);
  const linked = { ...area, zone_id: zone.id };
  await page.route(night + 'zones/61/items', r => r.fulfill({ json: { zone, items: [item], areas: [linked] } }));
  await page.route(night + 'areas/94/checklist', r => r.fulfill({ json: {
    area: linked, zone_items: [{ ...item, override_service_id: service.id, effective_text: item.text }], own_items: [], effective: [item],
  } }));
  await click(page, '[data-dtab=items]');
  await click(page, '[data-ov="83"]');
  await page.locator('#ov-service').selectOption('');
  expect(await payload(page, 'areas/94/overrides/83', modal, 'PUT')).toMatchObject({ service_id: null });
});
