import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const zone = { id: 11, name: 'Виллы', sort_order: 10, active: true, areas_total: 2, items_total: 1 };
const item = { id: 31, text: 'Освещение', sort_order: 10, active: true, service_id: null, service_name: '' };
const own = { ...item, id: 32, text: 'Бассейн' };
const area = { id: 21, name: 'Вилла 1', zone_id: 11, category: 'Виллы', zone_name: 'Виллы',
  active: true, items: [own], items_total: 1, effective_total: 2, sort_order: 10 };
const service = { id: 41, name: 'Инженеры', active: true, sort_order: 10, items_total: 1,
  chat_ids: [-123], use_telegram: true, use_email: false, ready: true, ready_telegram: true };

async function openDict(page, { canEdit = true, empty = false, startDate } = {}) {
  await login(page, 'admin');
  const zones = empty ? [] : [zone, { ...zone, id: 12, name: 'Парк', areas_total: 1, items_total: 0 }];
  const areas = empty ? [] : [structuredClone(area), { ...area, id: 22, name: 'Вилла 2' },
    { ...area, id: 23, name: 'Ворота', zone_id: 12, zone_name: 'Парк', category: 'Парк' }];
  const services = empty ? [] : [service];
  const template = { ...item };
  await page.route('**/api/night/**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice('/api/night/'.length);
    if (path === 'start-date') return startDate
      ? startDate(route) : route.fulfill({ json: { start_date: '2027-01-01' } });
    if (req.method() !== 'GET') return route.fulfill({ status: 400, json: { detail: 'Неожиданная запись' } });
    if (path === 'zones') return route.fulfill({ json: { zones, can_edit: canEdit } });
    if (path === 'areas') return route.fulfill({ json: { areas, can_edit: canEdit } });
    if (path === 'services') return route.fulfill({ json: { services, can_edit: canEdit } });
    for (const z of zones) {
      if (path === 'zones/' + z.id + '/items') return route.fulfill({ json: {
        zone: z, items: z.id === 11 ? [template] : [], areas: areas.filter(a => a.zone_id === z.id),
      } });
    }
    for (const a of areas) {
      if (path === 'areas/' + a.id + '/checklist') return route.fulfill({ json: {
        area: a, own_items: a.items.filter(i => i.active),
        effective: a.zone_id === 11 && template.active ? [template, own] : [own],
        zone_items: a.zone_id === 11 && template.active
          ? [{ ...template, effective_text: template.text, in_checklist: true }] : [],
      } });
    }
    return route.continue();
  });
  await page.goto('/#/settings/night');
  await expect(page.locator('#da-zone')).toBeVisible();
  return { areas, template, services };
}

const click = (page, selector) => page.locator(selector).click();
const save = page => click(page, '[role=dialog] [data-ok]');
const host = page => page.locator('#dict-host');

test('выбор зоны с клавиатуры не вызывает правку и сохраняет фокус', async ({ page }) => {
  await openDict(page);
  const park = page.locator('[data-dz="12"]').getByRole('button', { name: 'Парк' });
  await expect(park).toBeVisible();
  await park.press('Enter');
  await expect(host(page)).toContainText('Ворота');
  await expect(park).toHaveAttribute('aria-pressed', 'true');
  await expect(park).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.locator('[data-zedit="12"]')).toBeFocused();
  await page.keyboard.press('Space');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(park).toHaveAttribute('aria-pressed', 'true');
});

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
      : route.fulfill({ json: typeof response === 'function' ? response() : response });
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

test('шаблон зоны принимает новый пункт со службой и сохраняет правку после отказа', async ({ page }) => {
  await openDict(page);
  await click(page, '[data-dtab="items"]');
  await required(page, '#di-add', 'Введите текст пункта');
  await page.locator('#di-text').fill(' Двери ');
  await page.locator('#di-service').selectOption('41');
  await retry(page, 'POST', 'zones/11/items', () => click(page, '#di-add'),
    { text: 'Двери', service_id: 41, sort_order: 100, active: true },
    { id: 35, sections_refreshed: 2 }, 'Пункт добавлен в шаблон зоны');
  await click(page, '[data-ziedit="31"]');
  await page.locator('#zi-text').fill(' Освещение входа ');
  await retry(page, 'PUT', 'zone-items/31', () => save(page),
    { text: 'Освещение входа', service_id: null, sort_order: 10, active: true },
    { removed_from_open: 0 }, 'Пункт шаблона сохранён');
});

test('отключение пункта зоны сохраняет формулировку, удаление показывает число изменений', async ({ page }) => {
  const { template } = await openDict(page);
  await click(page, '[data-dtab="items"]');
  await retry(page, 'PUT', 'zone-items/31', () => click(page, '[data-zitoggle="31"]'),
    { text: item.text, service_id: null, sort_order: 10, active: false }, () => {
      template.active = false;
      return { removed_from_open: 0 };
    });
  await expect(page.locator('[data-zitoggle="31"]')).toHaveText('Включить');
  await expect(page.locator('[data-ov="31"]')).toHaveCount(0);
  await retry(page, 'DELETE', 'zone-items/31', confirm(page, '[data-zidel="31"]'), null,
    { removed_from_open: 2 }, 'убрано из смен: 2');
});

test('индивидуальная правка и возврат к шаблону адресованы выбранному объекту', async ({ page }) => {
  await openDict(page);
  await click(page, '[data-acheck="21"]');
  await page.locator('#di-area').selectOption('22');
  await expect(page.locator('[data-own="22"]')).toBeVisible();
  await click(page, '[data-ov="31"]');
  await expect(page.getByRole('dialog')).toContainText('Вилла 2');
  await page.locator('#ov-text').fill(' Фонарь ');
  await page.locator('#ov-service').selectOption('41');
  const path = 'areas/22/overrides/31';
  await retry(page, 'PUT', path, () => save(page), { text: 'Фонарь', disabled: false, service_id: 41 },
    { sections_refreshed: 1, effective: [] }, 'пересобрано смен: 1');
  await click(page, '[data-ov="31"]');
  await retry(page, 'DELETE', path, () => click(page, '[data-reset]'), null,
    { sections_refreshed: 1 }, 'Пункт снова как в шаблоне зоны');
  await page.locator('#di-zone').selectOption('12');
  await expect(host(page)).toContainText('Шаблон зоны пуст');
  await expect(page.locator('#di-area')).toHaveValue('23');
});

test('свой пункт объекта допускает отмену правки и повторное сохранение', async ({ page }) => {
  await openDict(page);
  await click(page, '[data-acheck="21"]');
  await click(page, '[data-own="21"]');
  await required(page, '#it-add', 'Введите текст пункта');
  await page.locator('#it-text').fill(' Лестница ');
  await retry(page, 'POST', 'areas/21/items', () => click(page, '#it-add'),
    { text: 'Лестница', service_id: null, sort_order: 100, active: true },
    { id: 36, added_to_open_sections: 1 }, 'попал в открытых смен: 1');
  await click(page, '[data-it-edit="32"]');
  await page.locator('#ie-text').fill('Не сохранять');
  await click(page, '[role=dialog] [data-cancel]');
  await click(page, '[data-it-edit="32"]');
  await expect(page.locator('#ie-text')).toHaveValue(own.text);
  await page.locator('#ie-service').selectOption('41');
  await retry(page, 'PUT', 'items/32', () => save(page),
    { text: own.text, service_id: 41, sort_order: 10, active: true }, { ok: true }, 'Пункт сохранён');
  await click(page, '[data-back]');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('#di-area')).toHaveValue('21');
});

test('отключение своего пункта передаёт исходный текст и порядок', async ({ page }) => {
  const { areas } = await openDict(page);
  await click(page, '[data-aitems="21"]');
  await retry(page, 'PUT', 'items/32', () => click(page, '[data-it-toggle="32"]'),
    { text: own.text, service_id: null, sort_order: 10, active: false }, () => {
      areas[0].items[0].active = false;
      return { ok: true };
    });
  await expect(page.locator('[data-it-toggle="32"]')).toHaveText('Включить');
});

test('после отказа можно заново открыть свои пункты и повторить удаление', async ({ page }) => {
  await openDict(page);
  await retry(page, 'DELETE', 'items/32', async () => {
    await click(page, '[data-aitems="21"]');
    await confirm(page, '[data-it-del="32"]')();
  }, null, { removed_from_open: 0 }, 'Пункт удалён');
  await expect(page.locator('#it-add')).toBeVisible();
});

test('пустой справочник предлагает создать зону', async ({ page }) => {
  await openDict(page, { empty: true });
  await click(page, '[data-dtab="items"]');
  await expect(host(page)).toContainText('Сначала создайте зону');
  await expect(page.locator('#di-add')).toHaveCount(0);
});

test('ошибка шаблона допускает повтор и переход к обходу', async ({ page }) => {
  await openDict(page);
  await page.route('**/api/night/zones/11/items', route =>
    route.fulfill({ status: 503, json: { detail: 'Нет связи с сервером' } }), { times: 1 });
  await click(page, '[data-dtab="items"]');
  await expect(host(page)).toContainText('Нет связи с сервером');
  await click(page, '[data-dtab="items"]');
  await expect(host(page)).toContainText(item.text);
  await click(page, '#nd-to-night');
  await expect(page.locator('#view-night')).toBeVisible();
});

test('служба создаётся без получателей и отключается только после подтверждения', async ({ page }) => {
  await openDict(page);
  await click(page, '[data-dtab="services"]');
  await required(page, '#ns-add', 'Введите название службы');
  await page.locator('#ns-name').fill(' Охрана ');
  const fields = { name: 'Охрана', active: true, sort_order: 100, use_telegram: true, use_email: false, chat_ids: [] };
  await retry(page, 'POST', 'services', () => click(page, '#ns-add'), fields,
    { id: 42, service: { ...service, ...fields, id: 42, ready: false, ready_telegram: false } }, 'Служба добавлена');
  await click(page, '[data-sdel="41"]');
  await click(page, '[data-no]');
  await expect(page.locator('[data-sdel="41"]')).toBeVisible();
  await retry(page, 'DELETE', 'services/41', confirm(page, '[data-sdel="41"]'), null,
    { items_total: 1 }, 'Служба отключена');
});

test('служба сохраняет выбранные чаты, адрес и копию после повторной отправки', async ({ page }) => {
  await openDict(page);
  await page.route('**/api/notify/chats', route => route.fulfill({ json: { chats: [
    { chat_id: -123, title: 'Первый', kind: 'group', used_by: ['Инженеры'] },
    { chat_id: -456, title: 'Второй', kind: 'group', used_by: ['Охрана'] },
  ] } }));
  await click(page, '[data-dtab="services"]');
  await click(page, '[data-sedit="41"]');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('уже: Охрана');
  await expect(page.locator('[data-chat="-123"]')).toBeChecked();
  await dialog.locator('label').filter({ hasText: 'Первый' }).click();
  await dialog.locator('label').filter({ hasText: 'Второй' }).click();
  await dialog.locator('label').filter({ hasText: 'Письмо' }).click();
  await page.locator('#sv-to').fill('office@example.org');
  await page.locator('#sv-copy').fill(' duty@example.org ');
  await page.locator('#sv-note').fill(' Ночная смена ');
  const fields = { name: service.name, sort_order: 10, active: true, use_telegram: true, use_email: true,
    chat_ids: [-456], email_to: 'office@example.org', email_copy: 'duty@example.org', note: 'Ночная смена' };
  await retry(page, 'PUT', 'services/41', () => save(page), fields,
    { service: { ...service, ...fields }, open_items_updated: 3 }, 'обновлено пунктов в открытых сменах: 3');
  await expect(dialog).toHaveCount(0);
});

test('прямая ссылка на службы отличает пустой каталог от ошибки и позволяет перейти к зоне', async ({ page }) => {
  await openDict(page);
  await page.route('**/api/notify/chats', route => route.fulfill({ json: { chats: [] } }));
  await page.goto('/#/settings/night/services');
  await click(page, '[data-sedit="41"]');
  await expect(page.getByRole('dialog')).toContainText('Каталог чатов пуст');
  await expect(page.getByRole('dialog').getByRole('alert')).toHaveCount(0);
  await click(page, '[role=dialog] [data-cancel]');
  await click(page, '[data-dz="12"] .dz-name');
  await expect(page.locator('#da-zone')).toHaveValue('12');
  await expect(host(page)).toContainText('Ворота');
});

test('из общего списка объектов открывается чек-лист выбранной зоны', async ({ page }) => {
  await openDict(page);
  await page.locator('#da-zone').selectOption('');
  await expect(host(page).locator('.rule-row')).toHaveCount(3);
  await click(page, '[data-dtab="items"]');
  await expect(page.locator('#di-zone')).toHaveValue('11');
  await expect(page.locator('#di-area')).toHaveValue('21');
});

test('в режиме просмотра видны готовность служб и индивидуальные исключения без правки', async ({ page }) => {
  const { services } = await openDict(page, { canEdit: false });
  services.push(
    { ...service, id: 42, name: 'Уборка', use_email: true, ready_email: true, email_to: 'clean@example.org',
      note: 'Дежурные', use_telegram: false, chat_ids: [] },
    { ...service, id: 43, name: 'Ремонт', active: false, use_email: true, ready_email: false,
      ready: false, ready_telegram: false, chat_ids: [] },
  );
  await click(page, '[data-dtab="services"]');
  await expect(host(page)).toContainText('ящик: clean@example.org');
  await expect(host(page)).toContainText('чат (не закреплён) + письмо (нет ящика)');
  await expect(host(page)).toContainText('не готова к отправке');
  await expect(host(page).locator('button')).toHaveCount(0);
  await page.route('**/api/night/areas/21/checklist', route => route.fulfill({ json: {
    area, own_items: [], effective: [], zone_items: [{ ...item, disabled: true, in_checklist: false }],
  } }));
  await click(page, '[data-dtab="items"]');
  await expect(host(page)).toContainText('не проверяется');
  await expect(host(page)).toContainText('итоговый чек-лист объекта: 0');
  await expect(page.locator('#di-add, [data-ov], [data-ziedit]')).toHaveCount(0);
});

test('в зоне без объектов доступен шаблон, но нет индивидуальных правок', async ({ page }) => {
  const { areas, template } = await openDict(page);
  areas.length = 0;
  Object.assign(template, { service_id: service.id, service_name: service.name });
  await click(page, '[data-dtab="items"]');
  await expect(host(page)).toContainText('В зоне нет объектов');
  await expect(host(page)).toContainText(service.name);
  await expect(page.locator('#di-area')).toHaveCount(0);
  await click(page, '[data-ziedit="31"]');
  await expect(page.locator('#zi-service')).toHaveValue('41');
});

test('форма показывает индивидуальную формулировку и службу поверх шаблона', async ({ page }) => {
  const { template } = await openDict(page);
  Object.assign(template, { overrides: 1, service_name: 'Охрана', service_id: 42 });
  await page.route('**/api/night/areas/21/checklist', route => route.fulfill({ json: {
    area, own_items: [], effective: [{ ...item, text: 'Свет у входа' }],
    zone_items: [{ ...template, in_checklist: true, override_text: 'Свет у входа', effective_text: 'Свет у входа',
      override_service_id: service.id, effective_service_name: service.name }],
  } }));
  await click(page, '[data-acheck="21"]');
  await expect(host(page)).toContainText('своя формулировка');
  await expect(host(page)).toContainText('своя служба');
  await expect(host(page)).toContainText('в шаблоне зоны: Освещение · Охрана');
  await click(page, '[data-ov="31"]');
  await expect(page.locator('#ov-text')).toHaveValue('Свет у входа');
  await expect(page.locator('#ov-service')).toHaveValue('41');
});

const dateField = page => page.getByLabel('Дата начала ночных отчётов');

test('Дата начала ночных смен обязательна, перенос назад требует подтверждения', async ({ page }) => {
  const writes = [];
  let day = '2027-01-01';
  await openDict(page, { startDate: route => {
    const req = route.request();
    if (req.method() === 'PUT') {
      writes.push(req.postDataJSON());
      day = req.postDataJSON().start_date;
    }
    return route.fulfill({ json: { start_date: day } });
  } });
  const input = dateField(page);
  const submit = page.getByRole('button', { name: 'Сохранить дату' });
  await expect(input).toHaveValue('2027-01-01');
  await input.fill('');
  await submit.click();
  await expect(input).toHaveJSProperty('required', true);
  await input.fill('2026-12-31');
  await submit.click();
  await expect(page.getByRole('dialog')).toContainText('31.12.2026');
  await expect(page.getByRole('dialog')).toContainText('31 день');
  await click(page, '[data-no]');
  await expect(input).toHaveValue('2027-01-01');
  expect(writes).toEqual([]);
  await input.fill('2026-12-31');
  await submit.click();
  await click(page, '[data-yes]');
  await expect(page.getByText('Дата начала сохранена')).toBeVisible();
  expect(writes).toEqual([{ start_date: '2026-12-31', expected_start_date: '2027-01-01' }]);
  await expect(host(page)).toContainText('Вилла 1');
  day = '2027-02-01';
  await page.reload();
  await expect(input).toHaveValue(day);
});

test('Дата начала ночных смен допускает повтор после ошибок чтения и записи', async ({ page }) => {
  let reads = 0, writes = 0;
  const pending = Promise.withResolvers();
  await openDict(page, { startDate: async route => {
    if (route.request().method() === 'GET') {
      if (++reads === 1) return route.fulfill({ status: 503, json: { detail: 'Дата недоступна' } });
      return route.fulfill({ json: { start_date: '2027-01-01' } });
    }
    if (++writes === 1) return route.fulfill({ status: 422, json: { detail: 'Ошибка записи даты' } });
    await pending.promise;
    return route.fulfill({ json: { start_date: '2027-01-02' } });
  } });
  await expect(page.getByText(/Дата недоступна/)).toBeVisible();
  await expect(host(page)).toContainText('Вилла 1');
  await page.getByRole('button', { name: 'Повторить' }).click();
  const input = dateField(page);
  const submit = page.getByRole('button', { name: 'Сохранить дату' });
  await input.fill('2027-01-02');
  await submit.click();
  await expect(page.getByText(/Ошибка записи даты/)).toBeVisible();
  await expect(input).toHaveValue('2027-01-01');
  await input.fill('2027-01-02');
  await submit.dblclick();
  await expect(submit).toBeDisabled();
  await expect(input).toBeDisabled();
  pending.resolve();
  await expect(submit).toBeEnabled();
  await expect(input).toHaveValue('2027-01-02');
  expect(writes).toBe(2);
});

for (const mode of ['без права на дату', 'в режиме сотрудника']) {
  test('Дата начала ночных смен скрыта ' + mode, async ({ page }) => {
    await login(page, 'admin');
    const requests = [];
    page.on('request', req => { if (req.url().endsWith('/api/night/start-date')) requests.push(req.url()); });
    await page.evaluate(async mode => {
      if (mode === 'в режиме сотрудника') window.state.user.impersonated = true;
      else window.state.perms = window.state.perms.filter(key => key !== 'night.start_date');
      (await import('/static/js/modules/settings.js')).settingsOpen('night');
    }, mode);
    await expect(page.locator('#nz-add')).toBeVisible();
    await expect(dateField(page)).toHaveCount(0);
    expect(requests).toEqual([]);
  });
}

test('Дата начала ночных смен обновляется при конфликте с другой вкладкой', async ({ page }) => {
  const writes = [];
  let day = '2027-01-01';
  await openDict(page, { startDate: route => {
    const req = route.request();
    if (req.method() === 'GET') return route.fulfill({ json: { start_date: day } });
    writes.push(req.postDataJSON());
    if (writes.length === 1) {
      day = '2027-01-03';
      return route.fulfill({ status: 409, json: { detail: 'Дата изменена в другой вкладке' } });
    }
    return route.fulfill({ json: { start_date: '2027-01-02' } });
  } });
  const input = dateField(page);
  const submit = page.getByRole('button', { name: 'Сохранить дату' });
  await input.fill('2027-01-02');
  await submit.click();
  await expect(page.getByText('Дата изменена в другой вкладке')).toBeVisible();
  await expect(input).toHaveValue('2027-01-03');
  await input.fill('2027-01-02');
  await submit.click();
  await expect(page.getByRole('dialog')).toContainText('02.01.2027');
  await click(page, '[data-yes]');
  await expect(input).toHaveValue('2027-01-02');
  expect(writes).toEqual([
    { start_date: '2027-01-02', expected_start_date: '2027-01-01' },
    { start_date: '2027-01-02', expected_start_date: '2027-01-03' },
  ]);
});

test('Недоступные группы сохраняются у службы и возвращаются после добавления бота', async ({ page }) => {
  const { services } = await openDict(page);
  services[0] = { ...service, chat_ids: [-123, -456, -789], unavailable_chat_ids: [-123, -789] };
  const chats = [
    { chat_id: -123, title: 'Инженеры', kind: 'group', available: false },
    { chat_id: -456, title: 'Диспетчеры', kind: 'supergroup', available: true },
    { chat_id: -900, title: 'Прежний чат', kind: 'group', available: false },
  ];
  await page.route('**/api/notify/chats', route => route.fulfill({ json: { chats } }));
  await page.route('**/api/night/services/41', route => route.fulfill({ json: { open_items_updated: 0 } }));
  await click(page, '[data-dtab="services"]');
  await expect(host(page)).toContainText('Недоступные группы Telegram');
  await expect(host(page)).toContainText('-123, -789');
  await click(page, '[data-sedit="41"]');
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('label').filter({ hasText: 'Инженеры' })).toContainText('Бот удалён');
  await expect(dialog).toContainText('автоматически');
  await expect(dialog.locator('[data-chat="-123"]')).toBeChecked();
  await expect(dialog.locator('[data-chat="-900"]')).toBeDisabled();
  await page.locator('#sv-note').fill('Дежурные');
  const [request] = await Promise.all([page.waitForRequest('**/api/night/services/41'), save(page)]);
  expect(request.postDataJSON().chat_ids).toEqual([-123, -456, -789]);
  await expect(dialog).toHaveCount(0);
  services[0] = { ...services[0], unavailable_chat_ids: [] };
  chats[0].available = true;
  chats.push({ chat_id: -789, title: 'Смена', kind: 'group', available: true });
  await click(page, '[data-dtab="services"]');
  await expect(host(page)).not.toContainText('Недоступные группы Telegram');
  await click(page, '[data-sedit="41"]');
  await expect(dialog.locator('[data-chat="-123"]')).toBeChecked();
  await expect(dialog.locator('[data-chat="-123"]')).toBeEnabled();
  await expect(dialog.locator('label').filter({ hasText: 'Инженеры' })).not.toContainText('Бот удалён');
});

test('Недоступные группы отличимы от отсутствия привязки даже при сбое каталога', async ({ page }) => {
  const { services } = await openDict(page);
  services[0] = { ...service, unavailable_chat_ids: [-123], ready: false, ready_telegram: false };
  await page.route('**/api/notify/chats', route => route.fulfill({ status: 503, json: { detail: 'Нет связи' } }));
  await click(page, '[data-dtab="services"]');
  await expect(host(page)).toContainText('Недоступные группы Telegram');
  await expect(host(page)).not.toContainText('чат (не закреплён)');
  await click(page, '[data-sedit="41"]');
  await expect(page.getByRole('dialog')).toContainText('Прежние привязки сохранятся');
  await expect(page.getByRole('dialog')).toContainText('-123');
});
