import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const zone = { id: 11, name: 'Виллы', sort_order: 10, active: true, areas_total: 2, items_total: 1 };
const item = { id: 31, text: 'Освещение', sort_order: 10, active: true, service_id: null, service_name: '' };
const own = { ...item, id: 32, text: 'Бассейн' };
const area = { id: 21, name: 'Вилла 1', zone_id: 11, category: 'Виллы', zone_name: 'Виллы',
  active: true, items: [own], items_total: 1, effective_total: 2, sort_order: 10 };
const service = { id: 41, name: 'Инженеры', active: true, sort_order: 10, items_total: 1,
  chat_ids: [-123], use_telegram: true, use_email: false, ready: true, ready_telegram: true };

async function openDict(page, { canEdit = true, empty = false } = {}) {
  await login(page, 'admin');
  const zones = empty ? [] : [zone, { ...zone, id: 12, name: 'Парк', areas_total: 1, items_total: 0 }];
  const areas = empty ? [] : [area, { ...area, id: 22, name: 'Вилла 2' },
    { ...area, id: 23, name: 'Ворота', zone_id: 12, zone_name: 'Парк', category: 'Парк' }];
  const services = empty ? [] : [service];
  await page.route('**/api/night/**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice('/api/night/'.length);
    if (req.method() !== 'GET') return route.fulfill({ status: 400, json: { detail: 'Неожиданная запись' } });
    if (path === 'zones') return route.fulfill({ json: { zones, can_edit: canEdit } });
    if (path === 'areas') return route.fulfill({ json: { areas, can_edit: canEdit } });
    if (path === 'services') return route.fulfill({ json: { services, can_edit: canEdit } });
    for (const z of zones) {
      if (path === 'zones/' + z.id + '/items') return route.fulfill({ json: {
        zone: z, items: z.id === 11 ? [item] : [], areas: areas.filter(a => a.zone_id === z.id),
      } });
    }
    for (const a of areas) {
      if (path === 'areas/' + a.id + '/checklist') return route.fulfill({ json: {
        area: a, own_items: a.items, effective: a.zone_id === 11 ? [item, own] : [own],
        zone_items: a.zone_id === 11 ? [{ ...item, effective_text: item.text, in_checklist: true }] : [],
      } });
    }
    return route.continue();
  });
  await page.goto('/#/settings/night');
  await expect(page.locator('#da-zone')).toBeVisible();
}

const click = (page, selector) => page.locator(selector).click();
const save = page => click(page, '[role=dialog] [data-ok]');
const host = page => page.locator('#dict-host');

test('фильтр «все зоны» показывает объекты разных зон', async ({ page }) => {
  await openDict(page);
  await expect(host(page).locator('.rule-row')).toHaveCount(2);
  await page.locator('#da-zone').selectOption('');
  await expect(host(page).locator('.rule-row')).toHaveCount(3);
  await expect(host(page)).toContainText('Ворота');
  await click(page, '[data-dz="12"] .dz-name');
  await expect(host(page).locator('.rule-row')).toHaveCount(1);
  await expect(host(page)).toContainText('Ворота');
});

test('сбой загрузки чек-листа не выдаётся за отсутствие объектов', async ({ page }) => {
  await openDict(page);
  await page.route('**/api/night/areas/21/checklist', route =>
    route.fulfill({ status: 503, json: { detail: 'Чек-лист временно недоступен' } }), { times: 1 });
  await click(page, '[data-acheck="21"]');
  await expect(host(page)).toContainText('Чек-лист временно недоступен');
  await expect(host(page)).not.toContainText('В зоне нет объектов');
  await click(page, '[data-dtab="items"]');
  await expect(page.locator('#di-area')).toHaveValue('21');
});

test('в режиме просмотра свои пункты видны без кнопок изменения', async ({ page }) => {
  await openDict(page, { canEdit: false });
  await expect(page.locator('#nz-add')).toHaveCount(0);
  await click(page, '[data-aitems="21"]');
  await expect(page.getByRole('dialog')).toContainText('Бассейн');
  await expect(page.locator('#it-add, [data-it-edit], [data-it-del], [data-it-toggle]')).toHaveCount(0);
});

test('при ошибке каталога можно изменить службу без сброса привязанных чатов', async ({ page }) => {
  await openDict(page);
  await page.route('**/api/notify/chats', route => route.fulfill({ status: 503, json: { detail: 'Нет связи' } }));
  await click(page, '[data-dtab="services"]');
  await click(page, '[data-sedit="41"]');
  await page.locator('#sv-name').fill('Дежурные инженеры');
  const warning = await page.getByRole('dialog').innerText();
  await page.route('**/api/night/services/41', route => route.fulfill({ json: { open_items_updated: 0 } }));
  const [request] = await Promise.all([page.waitForRequest('**/api/night/services/41'), save(page)]);
  expect(request.postDataJSON()).toMatchObject({ name: 'Дежурные инженеры', chat_ids: [-123] });
  expect(warning).toContain('Не удалось загрузить каталог чатов');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
