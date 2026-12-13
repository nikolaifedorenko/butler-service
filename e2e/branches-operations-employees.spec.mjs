import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { signOutAfterResponse } from './branches-operations-session.mjs';

const directory = '**/api/employees?include_deleted=true';
const base = { id: 87651, full_name: 'Сотрудник', active: false, position: '', schedule_group: '',
  contacts: [{ name: 'Коллега', phone: '', relation: '' }] };
const employee = '**/api/employees/' + base.id;
const groups = '**/api/group-choices';
const values = '**/api/tabel-values';
const request = (page, path, control) => Promise.all([page.waitForRequest(path), page.locator(control).click()]).then(([r]) => r.postDataJSON());
const open = (page, id = base.id) => page.evaluate(async id => {
  const { openEmployeeCard } = await import('/static/js/modules/employees.js');
  await openEmployeeCard(id);
}, id);
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const action = async (page, name) => { await open(page); await page.locator('#modal [data-' + name + ']').click(); };

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/employees/**', r => r.fulfill({ status: 422, json: { detail: 'Отказ операции' } }));
  await page.route(directory, r => r.fulfill({ json: [base] }));
  await page.route(employee + '/history', r => r.fulfill({ json: { positions: [], blocks: [{ group: 'Резерв' }],
    employment: [{ start: '2026-01-01', end: '2026-02-02' }] } }));
});

test('отсутствующий сотрудник и просмотр без права не открывают карточку', async ({ page }) => {
  await open(page, 87652);
  await toast(page, 'Сотрудник не найден');
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'employees.view'); });
  await open(page);
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('неактивный сотрудник сохраняет историю при отсутствии блока и должности', async ({ page }) => {
  await page.route('**/api/employees', r => r.fulfill({ json: [base] }));
  await page.evaluate(() => window.navigate('employees'));
  const row = page.locator('[data-card="87651"]');
  await expect(row).toContainText('неактивен');
  await row.click();
  await expect(page.locator('#modal')).toContainText('без блока');
  await expect(page.locator('#modal')).toContainText('неактивен');
  await page.locator('#modal [data-pos]').click();
  await expect(page.locator('#da-position')).toHaveValue('');
});

test('историческая карточка удалённого сотрудника доступна при отсутствии права изменения', async ({ page }) => {
  await page.route(directory, r => r.fulfill({ json: [{ ...base, deleted: true }] }));
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => !['employees.edit', 'employees.impersonate'].includes(p)); });
  await open(page);
  await expect(page.locator('#modal')).toContainText('удалён (хранится в истории)');
  await expect(page.locator('#modal [data-imp]')).toHaveCount(0);
});

test('перевод поддерживает ручной блок и восстанавливает пустой цикл по дате перевода', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: [{ name: 'Ручной', kind: 'manual' }, { name: 'Ротация', kind: 'cycle' }] }));
  await page.route(values, r => r.fulfill({ json: {} }));
  await action(page, 'block');
  await expect(page.locator('#da-pattern')).toContainText('вручную');
  await page.locator('#da-group').selectOption('Ротация');
  await page.locator('#da-anchor').clear();
  await page.locator('#da-cycle').clear();
  await page.locator('#da-date').fill('2026-12-01');
  const body = await request(page, employee + '/block-change', '#modal [data-ok]');
  expect(body).toMatchObject({ group: 'Ротация', kind: 'cycle', anchor: '2026-12-01', cycle: '3/3' });
});

test('при сбое списка блоков перевод предлагает стандартные смены', async ({ page }) => {
  await page.route(groups, r => r.abort());
  await action(page, 'block');
  await expect(page.locator('#da-group')).toHaveValue('Смена 1');
  await page.locator('#da-date').clear();
  const body = await request(page, employee + '/block-change', '#modal [data-ok]');
  expect(body.kind).toBe('base');
  expect(body.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
});

test('повторный приём без доступных блоков оставляет прежний график', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: [] }));
  await page.route(values, r => r.fulfill({ json: {} }));
  await action(page, 'rehire');
  await page.locator('#rh-date').clear();
  await expect(page.locator('#rh-group')).toHaveCount(0);
  const body = await request(page, employee + '/rehire', '#modal [data-ok]');
  expect(body).not.toHaveProperty('group');
  expect(body.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
});

test('при отмене выбора блока убираются настройки рабочего дня', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: [{ name: 'Резерв' }] }));
  await action(page, 'rehire');
  await page.locator('#rh-group').selectOption('Резерв');
  await expect(page.locator('#rh-value')).toBeVisible();
  await page.locator('#rh-group').selectOption('');
  await expect(page.locator('#rh-pattern')).toBeEmpty();
});

test('положительная корректировка обновляет историю и берёт сегодняшнюю дату', async ({ page }) => {
  await action(page, 'bank');
  await page.route(employee + '/bank-adjust', r => r.fulfill({ json: { bank_now: 4 } }));
  await page.route(employee + '/history', r => r.fulfill({ json: { bank_now: 4, bank_adjustments: [
    { id: 3, date: '2026-11-15', note: 'Перенос', hours: 4, author: 'Менеджер' }] } }));
  const date = await page.locator('#ba-date').inputValue();
  await page.locator('#ba-date').clear();
  await page.locator('#ba-note').fill('Перенос');
  await page.locator('#ba-hours').fill('4');
  const body = await request(page, employee + '/bank-adjust', '#modal [data-ok]');
  expect(body).toMatchObject({ date, hours: 4 });
  await expect(page.locator('#ba-list .balance-pos')).toContainText('+4');
  await toast(page, 'Применено +4');
});

test('редактор показывает имеющийся контакт и сохраняет его при сбое каталога смен', async ({ page }) => {
  await page.route(groups, r => r.abort());
  await page.route('**/api/employees/suggest-genitive', r => r.fulfill({ json: { genitive: '' } }));
  await action(page, 'edit');
  await expect(page.locator('.c-name')).toHaveValue('Коллега');
  await page.locator('#e-gen-suggest').click();
  await toast(page, 'Проверьте окончание фамилии');
  const body = await request(page, employee, '#modal [data-save]');
  expect(body.contacts).toEqual(base.contacts);
});

test('при создании с заданным паролем показывается логин без одноразового пароля', async ({ page }) => {
  await page.route('**/api/employees', r => r.fulfill({ json: r.request().method() === 'GET' ? [] : { ...base, username: 'new-staff' } }));
  await page.evaluate(() => window.navigate('employees'));
  await page.locator('#e-add').click();
  await page.locator('#e-full').fill(base.full_name);
  for (const field of ['#e-pass', '#e-pass2']) await page.locator(field).fill('synthetic-value');
  await page.locator('#modal [data-save]').click();
  await toast(page, 'Создан: Сотрудник, логин new-staff');
  await expect(page.locator('#ip-pass')).toHaveCount(0);
});

test('редактор понимает имена групп прежнего формата и сохраняет нестандартный цвет должности', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: ['Архив'] }));
  await page.route(directory, r => r.fulfill({ json: [{ ...base, schedule_group: 'Архив', group_color: '#6a7b8c' }] }));
  await action(page, 'edit');
  await expect(page.locator('#e-group')).toHaveValue('Архив');
  await expect(page.locator('#e-colors input:checked')).toHaveCount(0);
  const body = await request(page, employee, '#modal [data-save]');
  expect(body).toMatchObject({ schedule_group: 'Архив', group_color: '#6a7b8c' });
});

for (const [name, path] of [['block', values], ['rehire', values], ['edit', '**/api/subdivisions'],
  ['directory', '**/api/shift-types/tabel-codes']]) {
  test('после выхода задержанный ответ не открывает раздел сотрудника — ' + name, async ({ page }) => {
    const gate = Promise.withResolvers();
    await page.route(path, async r => {
      await gate.promise;
      await r.fulfill({ status: 503, json: { detail: 'Справочник недоступен' } });
    }, { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(path), name === 'directory'
      ? page.evaluate(() => { window.navigate('employees'); }) : action(page, name)]);
    try {
      await page.locator('#logout-btn').click();
      await expect(page.locator('#login-screen')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('#modal-backdrop')).toBeHidden();
    await expect(page.locator('#view-employees [data-card]')).toHaveCount(0);
  });
}

test('блок без специального режима использует обычный рабочий день', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: [{ name: 'Основной' }] }));
  await action(page, 'block');
  await expect(page.locator('#da-group')).toHaveValue('Основной');
  const body = await request(page, employee + '/block-change', '#modal [data-ok]');
  expect(body).toMatchObject({ group: 'Основной', kind: 'base' });
});

test('для департамента без названия из недоступного каталога сохраняется идентификатор', async ({ page }) => {
  await page.route(directory, r => r.fulfill({ json: [{ ...base, department: null, department_id: 67 }] }));
  await page.route('**/api/departments', r => r.abort());
  await action(page, 'edit');
  await expect(page.locator('#e-dep')).toBeDisabled();
  await expect(page.locator('#e-dep option:checked')).toHaveText('#67');
  const body = await request(page, employee, '#modal [data-save]');
  expect(body.department_id).toBe(67);
});

test('при истечении сессии во время перехода к сотруднику успех не показывается', async ({ page }) => {
  await page.unroute('**/api/employees/**');
  await page.evaluate(() => window.navigate('employees'));
  await page.locator('#view-employees tr[data-card]').filter({ hasText: 'Иванов' }).first().click();
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401, json: {} }));
  await page.locator('#modal [data-imp]').click();
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#toast-host')).not.toContainText('Вы смотрите интерфейс глазами сотрудника');
});

for (const path of ['/api/employees', '/api/employees/' + base.id + '/history']) {
  test('смена сессии после чтения данных не открывает карточку — ' + path, async ({ page }) => {
    await signOutAfterResponse(page, path);
    const history = [];
    page.on('request', req => { if (req.url().endsWith('/history')) history.push(req); });
    await open(page);
    await expect(page.locator('#login-screen')).toBeVisible();
    await expect(page.locator('#modal [data-pos]')).toHaveCount(0);
    expect(history.length).toBe(path.endsWith('/history') ? 1 : 0);
  });
}

test('в неполном контакте можно заполнить имя, сохранив телефон и родство', async ({ page }) => {
  const contact = { name: '', phone: '123', relation: 'брат' };
  await page.route(directory, r => r.fulfill({ json: [{ ...base, contacts: [contact] }] }));
  await action(page, 'edit');
  await expect(page.locator('.c-name')).toHaveValue('');
  await page.locator('.c-name').fill('Игорь');
  const body = await request(page, employee, '#modal [data-save]');
  expect(body.contacts).toEqual([{ ...contact, name: 'Игорь' }]);
});

test('при переводе из неполного справочника можно выбрать другой блок', async ({ page }) => {
  await page.route(groups, r => r.fulfill({ json: [{ title: 'Без кода' }, { name: 'Ручной', kind: 'manual' }] }));
  await action(page, 'block');
  await expect(page.locator('#da-value')).toBeVisible();
  await page.locator('#da-group').selectOption('Ручной');
  const body = await request(page, employee + '/block-change', '#modal [data-ok]');
  expect(body).toMatchObject({ group: 'Ручной', kind: 'manual' });
});
