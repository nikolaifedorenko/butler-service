import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

// Настоящие права и формат карточки, изолированный парк для каждой страницы.
// Записи остаются в браузере, включая повторные запросы после отказа.
async function park(page, changes = {}) {
  await login(page, 'admin');
  const response = await page.request.get('/api/cars');
  await expect(response).toBeOK();
  const data = await response.json();
  const car = data.cars.find(item => item.status === 'free');
  expect(car, 'В демо-парке нужен свободный кар').toBeDefined();
  Object.assign(car, { location: 'Север', has_key: true, ...changes });
  const cars = [car];
  const locations = [{ id: 901, name: 'Север', active: true, builtin: false, sort_order: 1 }];
  await page.route('**/api/cars**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() !== 'GET') return route.fulfill({ status: 400, json: { detail: 'Неожиданная запись' } });
    if (path === '/api/cars/locations') return route.fulfill({ json: { locations } });
    if (path !== '/api/cars') return route.continue();
    return route.fulfill({ json: { ...data, cars, me: { held: null, assigned: null, free_recommended: null } } });
  });
  await page.evaluate(() => window.navigate('cars'));
  await expect(page.locator('#cars-list')).toContainText('№' + car.number);
  return { car, cars, locations, path: '/api/cars/' + car.id };
}

async function act(page, kind) {
  const row = page.locator('#cars-list tbody tr');
  const control = row.locator('[data-act="' + kind + '"]');
  if (!await control.isVisible()) await row.locator('[data-menu-btn]').click();
  await control.click();
}

const ok = page => page.locator('[role=dialog] [data-ok]');
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);

async function retry(page, path, method, submit, update, message) {
  const attempts = [];
  const error = 'Отказ при проверке «' + message + '»';
  const handler = async route => {
    if (route.request().method() === 'GET') return route.fallback();
    attempts.push(route.request());
    if (attempts.length === 1) return route.fulfill({ status: 409, json: { detail: error } });
    update();
    await route.fulfill({ json: { ok: true } });
  };
  await page.route('**' + path, handler);
  await submit();
  await expect(page.locator('.toast.err').filter({ hasText: error }).last()).toBeVisible();
  await submit();
  await expect.poll(() => attempts.length).toBe(2);
  await expect(page.locator('.toast.ok').filter({ hasText: message }).last()).toBeVisible();
  await page.unroute('**' + path, handler);
  expect(attempts.map(r => r.method())).toEqual([method, method]);
  return attempts;
}

async function save(page, path, body, update, message, method = 'POST') {
  const requests = await retry(page, path, method, () => ok(page).click(), update, message);
  for (const req of requests) expect(req.postDataJSON()).toEqual(body);
  await expect(ok(page)).toHaveCount(0);
}

test('перехват закреплённого кара требует согласия и допускает отмену', async ({ page }) => {
  const { car, path } = await park(page, { assigned_to: 908, assigned_name: 'Иванов', has_key: false });
  const requests = [];
  await page.route('**' + path + '/take', route => {
    const body = route.request().postDataJSON();
    requests.push(body);
    if (!body.ack_assigned) return route.fulfill({ status: 409, json: {
      detail: { interception: true, message: 'Закреплён за Ивановым' },
    } });
    Object.assign(car, { status: 'busy', status_title: 'Занят', holder_name: 'Администратор' });
    return route.fulfill({ json: { ok: true } });
  });
  await act(page, 'take');
  await expect(page.getByRole('dialog')).toContainText('Закреплён за Ивановым');
  await page.locator('[data-no]').click();
  expect(requests).toEqual([{ ack_assigned: false }]);
  await act(page, 'take');
  await page.locator('[data-yes]').click();
  await toast(page, 'ключа в карточке нет');
  await expect(page.locator('#cars-list')).toContainText('Администратор');
  expect(requests).toEqual([{ ack_assigned: false }, { ack_assigned: false }, { ack_assigned: true }]);
});

test('выдача внешнему сотруднику и передача с комментарием после отказа', async ({ page }) => {
  const { car, path } = await park(page);
  await act(page, 'give');
  await ok(page).click();
  await toast(page, 'Выберите сотрудника');
  await page.locator('#cg-name').fill(' Иванов ');
  await save(page, path + '/give', { employee_id: null, name: 'Иванов', with_key: true },
    () => Object.assign(car, { status: 'busy', status_title: 'Занят', holder_name: 'Иванов' }), 'выдан');
  await expect(page.locator('#cars-list')).toContainText('Иванов');
  await act(page, 'handover');
  await ok(page).click();
  await toast(page, 'Выберите сотрудника');
  await page.locator('#ch-name').fill(' Петров ');
  await page.locator('#ch-comment').fill(' На время обеда ');
  await save(page, path + '/handover', {
    employee_id: null, name: 'Петров', with_key: true, comment: 'На время обеда',
  }, () => { car.holder_name = 'Петров'; }, 'передан');
  await expect(page.locator('#cars-list')).toContainText('Петров');
});

test('возврат от имени держателя сохраняет фото и поля после ошибки', async ({ page }) => {
  const { car, path } = await park(page, { status: 'busy', holder_name: 'Петров', status_title: 'Занят' });
  await act(page, 'return');
  await page.locator('#cr-name').fill(' Петров ');
  await page.locator('#cr-charge').selectOption('half');
  await page.locator('#cr-comment').fill(' На стоянке ');
  const file = { name: 'return.png', mimeType: 'image/png', buffer: await page.locator('#cr-charge').screenshot() };
  await page.locator('#cr-file').setInputFiles(file);
  await expect(page.locator('#cr-file-name')).toContainText(file.name);
  const requests = await retry(page, path + '/return', 'POST', () => ok(page).click(),
    () => Object.assign(car, { status: 'free', status_title: 'Свободен', holder_name: null }), 'возвращён');
  for (const request of requests) {
    const form = await returnForm(request);
    expect(Object.fromEntries(form)).toMatchObject({
      by_name: 'Петров', location: 'Север', charge: 'half', key_returned: 'true', comment: 'На стоянке',
    });
    expect(form.get('file').name).toBe(file.name);
    expect(Buffer.from(await form.get('file').arrayBuffer())).toEqual(file.buffer);
  }
  await expect(page.locator('#cars-list')).toContainText('Свободен');
});

test('снятие закрепления и перевод на обслуживание с указанием причины', async ({ page }) => {
  const { car, path } = await park(page, { assigned_to: 908, assigned_name: 'Иванов' });
  await act(page, 'assign');
  await page.locator('#ca-emp').selectOption('');
  await save(page, path + '/assign', { employee_id: null },
    () => Object.assign(car, { assigned_to: null, assigned_name: null }), 'Закрепление сохранено');
  await expect(page.locator('#cars-list')).not.toContainText('Иванов');
  await act(page, 'status');
  await page.locator('#cs-status').selectOption('maintenance');
  await page.locator('#cs-note').fill(' Осмотр ');
  await save(page, path + '/status', { status: 'maintenance', note: 'Осмотр' },
    () => Object.assign(car, { status: 'maintenance', status_title: 'Обслуживание' }), 'Статус изменён');
  await expect(page.locator('#cars-list')).toContainText('Обслуживание');
});

test('парк проверяет номер и сохраняет исправленную карточку после отказа', async ({ page }) => {
  const { cars, car } = await park(page);
  await page.locator('#cars-add').click();
  await page.locator('#cd-add').click();
  await page.locator('#ca-number').fill('   ');
  await ok(page).click();
  await toast(page, 'Укажите номер кара');
  await page.locator('#ca-number').fill(' Т-91 ');
  const added = { ...car, id: 995, number: 'Т-91', location: '' };
  await save(page, '/api/cars', { number: 'Т-91' }, () => cars.push(added), 'добавлен');
  const row = page.getByRole('row').filter({ hasText: '№Т-91' });
  await row.getByRole('button', { name: 'Карточка' }).click();
  await expect(page.locator('#ce-number')).toHaveValue('Т-91');
  await page.locator('#ce-location').selectOption('Север');
  await page.locator('#ce-note').fill(' Гостевой ');
  const fields = { number: 'Т-91', location: 'Север', note: 'Гостевой', active: true };
  await save(page, '/api/cars/995', fields, () => Object.assign(added, fields), 'Карточка обновлена', 'PUT');
  await expect(row).toContainText('Гостевой');
  await expect(row).toContainText('Север');
  await page.locator('#cd-to-cars').click();
  await expect(page.locator('#cars-list')).toContainText('Т-91');
});

test('место стоянки можно переименовать, отключить, включить и удалить с подтверждением', async ({ page }) => {
  const { locations } = await park(page);
  await page.locator('#cars-locations').click();
  const add = page.locator('[data-loc-add]');
  await add.click();
  await toast(page, 'Введите название места');
  const location = { id: 902, name: 'Юг', active: true, builtin: false, sort_order: 2 };
  await page.locator('#loc-new').fill(' Юг ');
  const created = await retry(page, '/api/cars/locations', 'POST', () => add.click(),
    () => locations.push(location), 'Место добавлено');
  for (const req of created) expect(req.postDataJSON()).toEqual({ name: 'Юг' });
  const path = '/api/cars/locations/902';
  const rename = page.locator('[data-loc-rename="902"]');
  const toggle = page.locator('[data-loc-toggle="902"]');
  const remove = page.locator('[data-loc-del="902"]');
  page.once('dialog', dialog => dialog.dismiss());
  await rename.click();
  const renamed = await retry(page, path, 'PUT', async () => {
    page.once('dialog', dialog => dialog.accept(' Запад '));
    await rename.click();
  }, () => { location.name = 'Запад'; }, 'Переименовано');
  for (const req of renamed) expect(req.postDataJSON()).toEqual({ name: 'Запад' });
  await expect(page.getByText('Запад', { exact: true })).toBeVisible();
  for (const active of [false, true]) {
    const requests = await retry(page, path, 'PUT', () => toggle.click(), () => { location.active = active; },
      active ? 'Место включено' : 'Место отключено');
    for (const req of requests) expect(req.postDataJSON()).toEqual({ active });
    await expect(toggle).toHaveText(active ? 'Отключить' : 'Включить');
  }
  await remove.click();
  await page.locator('[data-no]').click();
  await expect(remove).toBeVisible();
  await retry(page, path, 'DELETE', async () => {
    await remove.click();
    await page.locator('[data-yes]').click();
  }, () => locations.splice(locations.indexOf(location), 1), 'Место удалено');
  await expect(remove).toHaveCount(0);
});

test('после некорректного ответа повторная загрузка возвращает список и фокус', async ({ page }) => {
  const { car, path } = await park(page);
  await page.route('**/api/cars', route => route.fulfill({ json: { cars: null } }), { times: 1 });
  await page.locator('#cars-refresh').click();
  await page.locator('#cars-retry').click();
  await expect(page.locator('#cars-list')).toBeFocused();
  await page.route('**' + path + '/take', route => route.fulfill({ status: 409, json: { detail: 'Кар уже занят' } }));
  await act(page, 'take');
  await toast(page, 'Кар уже занят');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('#cars-list')).toContainText('№' + car.number);
});

test('история показывает недоступное видео и запрашивает подтверждение удаления фото', async ({ page }) => {
  const { path } = await park(page);
  const photo = { id: 9901, url: '/api/photos/9901', filename: 'car.png', media_type: 'photo' };
  const history = [{ action: 'return', person: 'Иванов', location: 'Север', with_key: false,
    details: { comment: 'Осмотрен' }, photos: [photo, { id: 9902, url: null, media_type: 'video' }] }];
  await page.route('**' + path + '/history?*', route => route.fulfill({ json: { history } }));
  const image = await page.locator('#cars-list').screenshot();
  await page.route('**' + photo.url, route => route.request().method() === 'GET'
    ? route.fulfill({ contentType: 'image/png', body: image })
    : route.fulfill({ status: 405, json: { detail: 'Недопустимый запрос' } }));
  await act(page, 'history');
  const item = page.locator('.history-item');
  await expect(item).toContainText('Иванов · Север · без ключа');
  await expect(item).toContainText('Осмотрен');
  await expect(item).toContainText('видео недоступно');
  await expect(item.getByRole('img', { name: 'car.png' })).toBeVisible();
  await item.locator('[data-photo-del]').click();
  await page.locator('[data-no]').click();
  await retry(page, photo.url, 'DELETE', async () => {
    await act(page, 'history');
    await item.locator('[data-photo-del]').click();
    await page.locator('[data-yes]').click();
  }, () => { photo.url = null; }, 'Фото удалено');
  await act(page, 'history');
  await expect(item).toContainText('фото недоступно');
  await expect(item.locator('[data-photo-del]')).toHaveCount(0);
});

test('фильтр по статусу и меню строки открывают карточку нужного кара', async ({ page }) => {
  const { cars, car } = await park(page);
  cars.push({ ...car, id: 994, number: 'С-94', status: 'maintenance', status_title: 'Обслуживание' });
  await page.locator('#cars-refresh').click();
  await page.locator('#cars-filter [data-f=maintenance]').click();
  const table = page.locator('#cars-list');
  await expect(table.locator('tbody tr')).toHaveCount(1);
  await expect(table).toContainText('С-94');
  await act(page, 'edit');
  await expect(page.locator('#ce-number')).toHaveValue('С-94');
  await page.locator('[role=dialog] [data-cancel]').click();
  await page.locator('#cars-filter [data-f=all]').click();
  await expect(table.locator('tbody tr')).toHaveCount(2);
});

test('прокрутка страницы закрывает оторвавшееся от строки меню кара', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 480 });
  await park(page);
  const trigger = page.locator('#cars-list [data-menu-btn]');
  await trigger.click();
  await expect(page.getByRole('menuitem', { name: 'История' })).toBeVisible();
  await page.locator('#cars-refresh').scrollIntoViewIfNeeded();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
});

test('справочник без права управления показывает пустой парк без кнопок записи', async ({ page }) => {
  const { cars, locations } = await park(page);
  cars.length = 0;
  locations.length = 0;
  await page.route('**/api/cars/meta', async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), can_manage: false, can_edit_park: false } });
  });
  await page.locator('#cars-locations').click();
  await expect(page.locator('#cd-to-cars')).toBeVisible();
  await page.reload();
  await expect(page.getByText('Парк пуст', { exact: true })).toBeVisible();
  await expect(page.getByText('Мест пока нет', { exact: true })).toBeVisible();
  await expect(page.getByText(/Только просмотр: для правок парка/)).toBeVisible();
  await expect(page.locator('#cd-add, #loc-new, [data-loc-add]')).toHaveCount(0);
  await page.locator('#cd-to-cars').click();
  await expect(page.locator('#cars-list')).toContainText('Парк пока пуст');
});

async function returnForm(request) {
  const type = request.headers()['content-type'];
  expect(type).toMatch(/^multipart\/form-data; boundary=/);
  return new Response(request.postDataBuffer(), { headers: { 'content-type': type } }).formData();
}

test('возврат без ключа и фото не отправляет лишних полей', async ({ page }) => {
  const { car, path } = await park(page, {
    status: 'busy', status_title: 'Занят', holder_name: 'Петров', has_key: false,
    condition: 'bad', on_charge: true, clean: false, canopy: false, trash: true,
  });
  await act(page, 'return');
  await expect(page.locator('#cr-key')).toHaveCount(0);
  const requests = await retry(page, path + '/return', 'POST', () => ok(page).click(),
    () => Object.assign(car, { status: 'maintenance', status_title: 'Обслуживание', holder_name: null }), 'возвращён');
  for (const req of requests) {
    const form = await returnForm(req);
    for (const name of ['key_returned', 'file', 'by_name', 'by_employee_id']) expect(form.has(name)).toBe(false);
    expect(Object.fromEntries(form)).toMatchObject({
      condition: 'bad', on_charge: 'true', clean: 'false', canopy: 'false', trash: 'true',
    });
  }
  await expect(page.locator('#cars-list')).toContainText('Обслуживание');
});

test('в справочнике менеджера отключённый кар сохраняет номер и закрепление', async ({ page }) => {
  const { car } = await park(page, { active: false, assigned_to: 908, assigned_name: 'Иванов' });
  await page.locator('#cars-locations').click();
  const row = page.getByRole('row').filter({ hasText: '№' + car.number });
  await expect(row).toContainText('отключён');
  await expect(row).toContainText('Иванов');
  await row.getByRole('button', { name: 'Карточка' }).click();
  await expect(page.locator('#ce-active')).not.toBeChecked();
  await page.locator('[role=dialog] [data-cancel]').click();
  await expect(row).toContainText('отключён');
});
