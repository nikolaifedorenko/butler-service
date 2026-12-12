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

// Первый ответ — отказ, второй — успех. Оба запроса должны сохранить введённые данные.
// Записи перехватываются до сервера, в том числе удаление объектов и настройка адресатов.
async function retry(page, method, path, submit, expected, response, success) {
  const url = '**/api/night/' + path;
  const attempts = [];
  const message = 'Отказ при операции ' + method + ' ' + path;
  const handle = route => {
    if (route.request().method() === 'GET') return route.fallback();
    attempts.push(route.request());
    return attempts.length === 1
      ? route.fulfill({ status: 409, json: { detail: message } })
      : route.fulfill({ json: response });
  };
  await page.route(url, handle);
  await submit();
  await expect(page.locator('.toast.err').filter({ hasText: message }).last()).toBeVisible();
  await submit();
  await expect.poll(() => attempts.length).toBe(2);
  if (success) await expect(page.locator('.toast.ok').filter({ hasText: success }).last()).toBeVisible();
  await page.unroute(url, handle);
  for (const req of attempts) {
    expect(req.method()).toBe(method);
    if (expected) expect(req.postDataJSON()).toEqual(expected);
  }
}

const confirm = (page, selector) => async () => {
  await click(page, selector);
  await click(page, '[role=dialog] [data-yes]');
};

async function required(page, button, message) {
  await click(page, button);
  await expect(page.locator('.toast.warn').filter({ hasText: message }).last()).toBeVisible();
}

test('создание зоны и изменение её порядка допускают повтор после отказа', async ({ page }) => {
  await openDict(page);
  await required(page, '#nz-add', 'Введите название зоны');
  await page.locator('#nz-name').fill(' Корпус ');
  await page.locator('#nz-order').fill('15');
  const fields = { name: 'Корпус', active: true, sort_order: 15 };
  await retry(page, 'POST', 'zones', () => click(page, '#nz-add'), fields,
    { ...fields, id: 13, items_total: 0, areas_total: 0 }, 'Зона «Корпус» добавлена');
  await click(page, '[data-zedit="11"]');
  await page.locator('#ze-order').fill('25');
  await retry(page, 'PUT', 'zones/11', () => save(page), { ...fields, name: zone.name, sort_order: 25 },
    { zone: { ...zone, sort_order: 25 } }, 'Зона сохранена');
  await retry(page, 'DELETE', 'zones/11', confirm(page, '[data-zdel="11"]'), null,
    { areas_left: 2 }, 'объектов осталось: 2');
});

test('одиночный объект и серия передают выбранные зоны и номера', async ({ page }) => {
  await openDict(page);
  await required(page, '#da-add', 'Введите название объекта');
  await page.locator('#da-name').fill(' Пост ');
  await page.locator('#da-new-zone').selectOption('12');
  await retry(page, 'POST', 'areas', () => click(page, '#da-add'),
    { name: 'Пост', zone_id: 12, category: 'Парк', sort_order: 100, active: true },
    { id: 25 }, 'Объект «Пост» добавлен');
  await page.locator('#db-prefix').fill('Вилла ');
  await page.locator('#db-start').fill('101');
  await page.locator('#db-count').fill('5');
  await retry(page, 'POST', 'areas/bulk', () => click(page, '#db-add'),
    { prefix: 'Вилла ', start: 101, count: 5, category: 'Виллы', zone_id: 11 },
    { created: 5 }, 'Создано объектов: 5');
});

test('смена зоны подставляет категорию, удаление предупреждает о фото открытых смен', async ({ page }) => {
  await openDict(page);
  await click(page, '[data-aedit="21"]');
  await page.locator('#ae-zone').selectOption('12');
  await page.locator('#ae-cat').fill('');
  await retry(page, 'PUT', 'areas/21', () => save(page),
    { name: area.name, active: true, sort_order: 10, zone_id: 12, category: 'Парк' },
    { sections_refreshed: 2 }, 'пересобрано смен: 2');
  await click(page, '[data-adel="22"]');
  await expect(page.getByRole('dialog')).toContainText('из всех открытых смен вместе с фото');
  await click(page, '[data-no]');
  await retry(page, 'DELETE', 'areas/22', confirm(page, '[data-adel="22"]'), null,
    { sections_removed: 1 }, 'убрано из отчётов: 1');
});
