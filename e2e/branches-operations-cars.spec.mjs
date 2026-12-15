import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { breakNextResponse } from './branches-operations-stream.mjs';
import { signOutAfterResponse } from './branches-operations-session.mjs';

const car = { id: 751, number: 'Т-51', active: true, status: 'busy', status_title: 'Занят', holder_name: 'Андреев',
  location: '', charge_title: '', has_key: false, last_checked_at: '2026-12-12T15:30:00+03:00', clean: true, canopy: true };
const path = '**/api/cars/751/';
const api = '**/api/cars';
const menu = '#cars-list [data-menu-btn]';
const ok = '#modal [data-ok]';
const go = (page, view = 'cars') => page.evaluate(v => window.navigate(v), view);
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
async function setup(page, { user = 'admin', fleet = car, me = {}, meta = {} } = {}) {
  await login(page, user);
  await page.route('**/api/cars/**', r => r.fulfill({ status: 403, json: { detail: 'Операция отклонена' } }));
  await page.route(api, r => r.fulfill({ json: { cars: [fleet], me } }));
  await page.route('**/api/cars/meta', r => r.fulfill({ json: { can_use: true, can_issue: true, can_edit_park: true, ...meta } }));
  await page.route('**/api/cars/locations', r => r.fulfill({ json: { locations: [] } }));
}
async function act(page, kind) {
  const control = page.locator('#cars-list [data-act="' + kind + '"]');
  await expect(control).toHaveCount(1);
  if (!await control.isVisible()) await page.locator(menu).click();
  await control.click();
}

for (const [operation, title] of [['return', 'возврата'], ['handover', 'передачи']]) {
  test('после ' + title + ' из «Моих отметок» данные обновляются один раз', async ({ page }) => {
    await setup(page, { user: 'ivanov', me: { held: car.id } });
    await go(page, 'me');
    await page.locator('#cs-' + operation).click();
    if (operation === 'handover') await page.locator('#ch-name').fill('Крылова');
    else await expect(page.locator('#cr-emp')).toHaveCount(0);
    let reads = 0;
    await page.route('**/api/punches/status', route => { reads++; return route.continue(); });
    await page.route(path + operation, r => r.fulfill({ json: { ok: true } }));
    await page.route(api, r => r.fulfill({ json: { cars: [], me: {} } }));
    await page.locator(ok).click();
    await expect(page.locator('#car-strip')).toContainText('Свободных каров нет');
    expect(reads).toBe(1);
  });
}

test('меню операций поддерживает переходы по краям, обратный Tab и закрытие снаружи', async ({ page }) => {
  await setup(page);
  await go(page);
  const trigger = page.locator(menu);
  const items = page.locator('#cars-list [role=menuitem]');
  await trigger.press('Enter');
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('End');
  await expect(items.last()).toBeFocused();
  await page.keyboard.press('Home');
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('a');
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(page.locator('#cars-list [data-act="return"]')).toBeFocused();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.click();
  await page.locator('#cars-list .who').click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.evaluate(async b => {
    b.click();
    b.click();
    await new Promise(requestAnimationFrame);
  });
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
});

test('сотрудник видит закрепление, время проверки и берёт кар с ключом', async ({ page }) => {
  const fleet = { ...car, has_key: true, status: 'free', status_title: 'Свободен', holder_name: '' };
  await setup(page, { user: 'ivanov', fleet, me: { assigned: car.id } });
  await page.route(path + 'take', r => r.fulfill({ json: { ok: true } }));
  await go(page);
  await expect(page.locator('#cars-list')).toContainText('закреплён за вами');
  await expect(page.locator('#cars-list')).toContainText('15:30');
  await expect(page.locator('.cars-work-next')).toContainText('место не указано');
  await act(page, 'take');
  await toast(page, 'Кар №Т-51 взят');
});

test('кар у сотрудника с отозванным правом остаётся виден без кнопок операций', async ({ page }) => {
  await setup(page, { me: { held: car.id }, meta: { can_use: false, can_issue: false } });
  await go(page);
  await expect(page.locator('.cars-work-next')).toContainText('Ваш кар');
  await expect(page.locator('.cars-work-next button')).toHaveCount(0);
  await expect(page.locator('#cars-list')).toContainText('у вас');
});

test('история без операций и возврат с ключом без указанного лица', async ({ page }) => {
  await setup(page);
  await page.route(path + 'history?*', r => r.fulfill({ json: { history: [{ action: 'return', with_key: true }] } }));
  await page.route(path + 'history?*', r => r.fulfill({ json: {} }), { times: 1 });
  await go(page);
  await act(page, 'history');
  await expect(page.locator('#modal')).toContainText('Операций пока не было');
  await page.keyboard.press('Escape');
  await act(page, 'history');
  await expect(page.locator('.history-item')).toContainText('с ключом');
});

test('возврат за сотрудника без ключа очищает фото перед отправкой', async ({ page }) => {
  await setup(page, { fleet: { ...car, has_key: true } });
  await page.evaluate(() => { window.state.employees = [{ id: 91, full_name: 'Крылова', position: '' }]; });
  await go(page);
  await act(page, 'return');
  await page.locator('#cr-emp').selectOption('91');
  await page.locator('#cr-key').uncheck();
  const file = page.locator('#cr-file');
  await file.setInputFiles({ name: 'sample.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('') });
  await expect(page.locator('#cr-file-name')).toContainText('0 КБ');
  await file.setInputFiles([]);
  await expect(page.locator('#cr-file-name')).toContainText('файл не выбран');
  const [req] = await Promise.all([page.waitForRequest(path + 'return'), page.locator(ok).click()]);
  const data = await new Response(req.postDataBuffer(), { headers: { 'content-type': req.headers()['content-type'] } }).formData();
  expect(data.get('by_employee_id')).toBe('91');
  expect(data.has('file')).toBe(false);
  expect(data.get('key_returned')).toBe('false');
});

test('отсутствие сотрудников в списке видно при закреплении и передаче', async ({ page }) => {
  await setup(page);
  await go(page);
  await page.evaluate(() => { window.state.employees = []; });
  await act(page, 'assign');
  await expect(page.locator('#modal')).toContainText('Список сотрудников доступен после загрузки');
  await expect(page.locator('#modal')).toContainText('ни за кем');
  await page.keyboard.press('Escape');
  await act(page, 'handover');
  await expect(page.locator('#modal')).toContainText('Список сотрудников доступен менеджерам');
});

test('сбой обновления при возвращении на вкладку сохраняет прежний список', async ({ page }) => {
  await setup(page);
  await go(page);
  await expect(page.locator('#cars-list')).toContainText(car.number);
  await page.route(api, r => r.fulfill({ status: 503, json: {} }), { times: 1 });
  const [res] = await Promise.all([page.waitForResponse(api), page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))]);
  expect(res.status()).toBe(503);
  await expect(page.locator('#cars-list')).toContainText(car.number);
});

for (const failed of [false, true]) {
  test('поздний ответ справочника стоянок после ухода ' + (failed ? 'с ошибкой' : 'без ошибки'), async ({ page }) => {
    await setup(page);
    const gate = Promise.withResolvers();
    const url = failed ? api : '**/api/cars/locations';
    await page.route(url, async r => {
      await gate.promise;
      if (failed) await r.fulfill({ status: 503, json: {} });
      else await r.fulfill({ json: {} });
    });
    const [req] = await Promise.all([page.waitForRequest(url), go(page)]);
    try { await go(page, 'today'); } finally { gate.resolve(); }
    await (await req.response()).finished();
    await expect(page.locator('#view-today')).toBeVisible();
    await expect(page.locator('#cars-list, #cars-retry')).toHaveCount(0);
  });
}

test('повторное нажатие обновления при долгом ответе не запускает лишний запрос', async ({ page }) => {
  await setup(page);
  await go(page);
  await expect(page.locator('#cars-list')).toBeVisible();
  const gate = Promise.withResolvers();
  let reads = 0;
  await page.route(api, async r => { reads++; await gate.promise; await r.fulfill({ json: { cars: [] } }); });
  try {
    await Promise.all([page.waitForRequest(api), page.locator('#cars-refresh').click()]);
    await page.locator('#cars-refresh').press('Enter');
  } finally { gate.resolve(); }
  await expect(page.locator('#cars-body')).toContainText('Парк пока пуст');
  expect(reads).toBe(1);
});

test('после сбоя запроса повторно нажатая кнопка повтора не запускает параллельную загрузку', async ({ page }) => {
  await setup(page);
  await page.route(api, r => r.fulfill({ status: 503, json: {} }), { times: 1 });
  await go(page);
  const gate = Promise.withResolvers();
  let reads = 0;
  await expect(page.locator('#cars-retry')).toBeVisible();
  await page.route(api, async r => { reads++; await gate.promise; await r.fulfill({ json: { cars: [] } }); });
  try {
    await Promise.all([page.waitForRequest(api), page.locator('#cars-retry').click()]);
    await page.locator('#cars-retry').press('Enter');
  } finally { gate.resolve(); }
  await expect(page.locator('#cars-body')).toContainText('Парк пока пуст');
  expect(reads).toBe(1);
});

test('снимок без имени сохраняется с понятным именем при возврате', async ({ page }) => {
  await setup(page);
  await go(page);
  await act(page, 'return');
  await page.locator('#cr-cam').setInputFiles({ name: '', mimeType: 'image/jpeg', buffer: Buffer.from('test') });
  await expect(page.locator('#cr-file-name')).toContainText('снимок камеры');
  const [req] = await Promise.all([page.waitForRequest(path + 'return'), page.locator(ok).click()]);
  const data = await new Response(req.postDataBuffer(), { headers: { 'content-type': req.headers()['content-type'] } }).formData();
  expect(data.get('file').name).toBe('photo.jpg');
});

test('пропавший список статусов не подставляет текущему кару другой статус', async ({ page }) => {
  await setup(page);
  await go(page);
  await act(page, 'status');
  await expect(page.locator('#cs-status option')).toHaveCount(0);
  await expect(page.locator('#cs-status')).toHaveValue('');
});

test('самостоятельные формы кара работают без внешнего обработчика обновления', async ({ page }) => {
  await setup(page);
  await go(page);
  await expect(page.locator(menu)).toBeVisible();
  const show = name => page.evaluate(async ({ name, car }) => {
    const forms = await import('/static/js/modules/cars.js');
    if (name === 'carAddModal') forms.carAddModal();
    else forms[name](car);
  }, { name, car });
  const save = async (url, message) => {
    await page.route(url, r => r.fulfill({ json: { ok: true } }), { times: 1 });
    await page.locator(ok).click();
    await toast(page, message);
    await expect(page.locator('#modal-backdrop')).toBeHidden();
  };
  await show('carAddModal');
  await page.locator('#ca-number').fill('Т-52');
  await save(api, 'Кар №Т-52 добавлен');
  await show('carEditModal');
  await save(api + '/751', 'Карточка обновлена');
  await show('carHandoverModal');
  await page.locator('#ch-name').fill('Крылова');
  await save(path + 'handover', 'Кар №Т-51 передан');
  await show('carReturnModal');
  await save(path + 'return', 'Кар №Т-51 возвращён');
});

test('нулевой срок хранения медиа означает отсутствие ограничения', async ({ page }) => {
  const limits = '**/api/photos/limits';
  await page.route(limits, r => r.fulfill({ json: { photo_retention_days: 0, video_retention_days: 0 } }));
  await page.route('**/api/health', r => r.abort());
  await setup(page);
  await go(page);
  await expect(page.locator('#cars-body')).toContainText('по часовому поясу объекта.');
  await page.evaluate(async () => { await (await import('/static/js/core.js')).loadMediaLimits(); });
  await act(page, 'return');
  await expect(page.locator('#modal')).toContainText('Хранение: фото бессрочно, видео бессрочно.');
});

test('смена сессии после чтения мест не сохраняет прежний список стоянок', async ({ page }) => {
  await setup(page);
  await page.route('**/api/cars/locations', r => r.fulfill({ json: { locations: [{ name: 'У ворот', active: true }] } }));
  await signOutAfterResponse(page, '/api/cars/locations');
  const places = await page.evaluate(async () => (await import('/static/js/modules/cars.js')).ensureCarLocations());
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(places).toEqual([]);
});

test('новый код статуса сохраняет серверную подпись в списке, у держателя и в справочнике', async ({ page }) => {
  // CarOut.status — строка. Клиент может ещё не знать обозначение, добавленное сервером.
  const fleet = { ...car, status: 'reserved', status_title: 'Зарезервирован' };
  await setup(page, { fleet, me: { held: fleet.id } });
  await go(page);
  for (const selector of ['#cars-list', '.cars-work-next']) {
    await expect(page.locator(selector + ' .badge.muted').filter({ hasText: fleet.status_title })).toBeVisible();
  }
  await page.goto('/#/settings/cars');
  await expect(page.locator('#st-body .badge.muted').filter({ hasText: fleet.status_title })).toBeVisible();
});

test('обрыв потока истории показывает тип ошибки и оставляет доступ к парку', async ({ page }) => {
  await setup(page);
  await go(page);
  await breakNextResponse(page, '/api/cars/751/history');
  await act(page, 'history');
  await toast(page, 'NetworkError');
  await expect(page.locator('#cars-list')).toContainText(car.number);
});

test('ответ без списка стоянок не мешает повторной загрузке', async ({ page }) => {
  await setup(page);
  const url = '**/api/cars/locations';
  const locations = [{ id: 301, name: 'У ворот', active: true }];
  await page.route(url, r => r.fulfill({ json: { locations } }));
  await page.route(url, r => r.fulfill({ json: {} }), { times: 1 });
  const places = await page.evaluate(async () => {
    const { ensureCarLocations } = await import('/static/js/modules/cars.js');
    return [await ensureCarLocations(), await ensureCarLocations()];
  });
  expect(places).toEqual([[], locations]);
});

test('изменение ширины закрывает меню без перехвата фокуса у поиска', async ({ page }) => {
  await setup(page);
  await go(page);
  const trigger = page.locator(menu);
  const search = page.locator('#cars-q');
  await trigger.click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  await search.focus();
  await expect(search).toBeFocused();
  await page.setViewportSize({ width: 1230, height: 720 });
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await expect(search).toBeFocused();
  await trigger.press('Enter');
  await expect(page.locator('#cars-list [role=menuitem]').first()).toBeFocused();
  await page.setViewportSize({ width: 1250, height: 720 });
  await expect(trigger).toBeFocused();
});
