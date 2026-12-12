import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

// Настоящие права и формат карточки, изолированный парк для каждой страницы.
// Записи остаются в браузере, включая повторные запросы после отказа.
async function park(page, changes = {}) {
  await login(page, 'admin');
  const data = await (await page.request.get('/api/cars')).json();
  const car = data.cars.find(item => item.status === 'free');
  Object.assign(car, { location: 'Север', has_key: true, ...changes });
  const locations = [{ id: 901, name: 'Север', active: true }];
  await page.route('**/api/cars**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() !== 'GET') return route.fulfill({ status: 400, json: { detail: 'Неожиданная запись' } });
    if (path === '/api/cars/locations') return route.fulfill({ json: { locations } });
    if (path !== '/api/cars') return route.continue();
    return route.fulfill({ json: { ...data, cars: [car], me: { held: null, assigned: null, free_recommended: null } } });
  });
  await page.evaluate(() => window.navigate('cars'));
  await expect(page.locator('#cars-list')).toContainText('№' + car.number);
  return { car, locations, path: '/api/cars/' + car.id };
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
  const error = 'Операция отклонена ' + message;
  const handler = async route => {
    if (route.request().method() === 'GET') return route.fallback();
    attempts.push(route.request());
    if (attempts.length === 1) return route.fulfill({ status: 409, json: { detail: error } });
    update();
    await route.fulfill({ json: { ok: true } });
  };
  await page.route('**' + path, handler);
  await submit();
  await toast(page, error);
  await submit();
  await expect.poll(() => attempts.length).toBe(2);
  await expect(page.locator('.toast.ok')).toContainText([message]);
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
    const form = await new Response(request.postDataBuffer(), { headers: {
      'content-type': request.headers()['content-type'],
    } }).formData();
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
