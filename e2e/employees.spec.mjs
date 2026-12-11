import { randomUUID } from 'node:crypto';
import { expect, test as base } from './fixtures.mjs';
import { DEMO_PASSWORD, login } from './helpers.mjs';

const test = base.extend({
  staff: async ({ page }, use) => {
    await login(page, 'admin');
    const { cookies } = await page.context().storageState();
    const headers = { 'X-CSRF-Token': cookies.find(cookie => cookie.name === 'tt_csrf').value };
    const suffix = randomUUID().slice(0, 8);
    const created = await page.request.post('/api/employees', { headers, data: {
      full_name: `Сотрудник Проверочный ${suffix}`, username: `e2e-staff-${suffix}`, password: DEMO_PASSWORD,
      hired_at: '2024-01-10', schedule_group: 'Смена 1', position: 'Батлер',
    } });
    await expect(created).toBeOK();
    const { id, full_name: fullName } = await created.json();
    try {
      const view = await openEmployees(page);
      const row = view.locator(`[data-card="${id}"]`);
      await expect(row).toBeVisible();
      await use({ id, fullName, row });
    } finally {
      await expect(await page.request.post(`/api/employees/${id}/delete`, { headers })).toBeOK();
    }
  },
});

async function openEmployees(page) {
  await page.locator('#sidenav').getByRole('button', { name: 'Сотрудники', exact: true }).click();
  const view = page.locator('#view-employees');
  await expect(view.getByRole('heading', { name: 'Сотрудники', exact: true })).toBeVisible();
  return view;
}

async function openAction(page, row, action, title) {
  await row.click();
  await page.getByRole('dialog').getByRole('button', { name: action, exact: true }).click();
  const dialog = page.getByRole('dialog', { name: title, exact: true });
  await expect(dialog).toBeVisible();
  return dialog;
}

async function submit(page, path, method, control) {
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === path && r.request().method() === method),
    control.click(),
  ]);
  return response;
}

test('приём проверяет форму, отправляет контакты и показывает одноразовый пароль', async ({ page }) => {
  await login(page, 'admin');
  const response = await page.request.get('/api/employees');
  await expect(response).toBeOK();
  const [sample] = await response.json();
  const view = await openEmployees(page);
  await view.getByRole('button', { name: 'Добавить сотрудника' }).click();
  const editor = page.getByRole('dialog', { name: 'Новый сотрудник' });
  const save = editor.getByRole('button', { name: 'Создать', exact: true });
  const fullName = 'Федоренко Николай Сергеевич';
  const genitive = 'Федоренко Николая Сергеевича';
  await page.route('**/api/employees', route => route.request().method() === 'POST'
    ? route.fulfill({ json: { ...sample, full_name: fullName, username: 'e2e-new-staff',
      initial_password: 'synthetic-password-for-ui-test' } })
    : route.fallback());

  await editor.getByRole('button', { name: 'Подсказать' }).click();
  await expect(page.locator('.toast.warn').filter({ hasText: 'Сначала заполните ФИО' })).toBeVisible();
  await save.click();
  await expect(page.locator('.toast.warn').filter({ hasText: 'Укажите ФИО' })).toBeVisible();
  await editor.locator('#e-full').fill(fullName);
  await editor.locator('#e-pass').fill('synthetic-input');
  await save.click();
  await expect(page.locator('.toast.warn').filter({ hasText: 'Пароли не совпадают' })).toBeVisible();
  await editor.locator('#e-pass').clear();
  await editor.getByRole('button', { name: 'Подсказать' }).click();
  await expect(editor.locator('#e-full-gen')).toHaveValue(genitive);
  const addContact = editor.getByRole('button', { name: 'Добавить контакт' });
  await addContact.click();
  await addContact.click();
  const contact = editor.locator('.contact-row').first();
  await contact.locator('.c-name').fill('  Контакт для связи  ');
  await contact.locator('.c-phone').fill(' +7 900 000-00-00 ');
  await contact.locator('.c-rel').fill(' родственник ');
  const created = await submit(page, '/api/employees', 'POST', save);
  expect(created.request().postDataJSON()).toMatchObject({
    full_name: fullName, full_name_genitive: genitive, password: null,
    emergency_name: 'Контакт для связи', emergency_phone: '+7 900 000-00-00',
    contacts: [{ name: 'Контакт для связи', phone: '+7 900 000-00-00', relation: 'родственник' }],
  });
  const account = page.getByRole('dialog', { name: 'Учётная запись создана' });
  await expect(account).toContainText('e2e-new-staff');
  await expect(account.locator('#ip-pass')).toHaveText('synthetic-password-for-ui-test');
  await account.getByRole('button', { name: 'Готово, передал' }).click();
  await expect(account).toBeHidden();
});

test('редактор сохраняет ввод после отказа и обновляет карточку после повтора', async ({ page, staff }) => {
  const path = `/api/employees/${staff.id}`;
  const editor = await openAction(page, staff.row, 'Изменить', `Изменить: ${staff.fullName}`);
  const fullName = 'Проверочный Сотрудник Изменённый';
  const phone = '+7 900 000-22-33';
  await editor.locator('#e-full').fill(fullName);
  await editor.locator('#e-phone').fill(phone);
  await page.route(`**${path}`, route => route.fulfill({ status: 409, json: { detail: 'Карточка временно недоступна' } }),
    { times: 1 });
  const save = editor.getByRole('button', { name: 'Сохранить', exact: true });
  expect((await submit(page, path, 'PUT', save)).status()).toBe(409);
  await expect(page.locator('.toast.err')).toContainText('Карточка временно недоступна');
  await expect(editor.locator('#e-full')).toHaveValue(fullName);
  await expect(editor.locator('#e-phone')).toHaveValue(phone);

  expect((await submit(page, path, 'PUT', save)).status()).toBe(200);
  await expect(editor).toBeHidden();
  await expect(staff.row).toContainText(fullName);
  await staff.row.click();
  await expect(page.getByRole('dialog', { name: fullName })).toContainText(phone);
});

test('перевод на должность показывает отказ и сохраняет историю после исправления', async ({ page, staff }) => {
  const path = `/api/employees/${staff.id}/position-change`;
  const dialog = await openAction(page, staff.row, 'Перевод на должность', 'Перевод на должность');
  await dialog.locator('#da-date').fill('2024-02-05');
  await dialog.getByLabel('Новая должность').clear();
  const apply = dialog.getByRole('button', { name: 'Провести' });
  expect((await submit(page, path, 'POST', apply)).status()).toBe(422);
  await expect(page.locator('.toast.err')).toContainText('Укажите новую должность');
  await expect(dialog.locator('#da-date')).toHaveValue('2024-02-05');

  await dialog.getByLabel('Новая должность').fill(' Старший батлер ');
  const transferred = await submit(page, path, 'POST', apply);
  expect(transferred.status()).toBe(200);
  expect(transferred.request().postDataJSON()).toEqual({ position: 'Старший батлер', date: '2024-02-05' });
  await expect(staff.row.getByRole('cell', { name: 'Старший батлер', exact: true })).toBeVisible();
  await staff.row.click();
  const card = page.getByRole('dialog');
  await expect(card.getByText('Батлер — с 10.01.2024 по 04.02.2024', { exact: true })).toBeVisible();
  await expect(card.getByText('Старший батлер — с 05.02.2024 — по настоящее время', { exact: true })).toBeVisible();
});

test('перевод на пятидневку сохраняет выбранные выходные и показывает новый блок', async ({ page, staff }) => {
  const dialog = await openAction(page, staff.row, 'Перевод в блок', 'Перевод между блоками графика');
  await dialog.getByLabel('Новый блок графика').selectOption('Пятидневка');
  const weekdays = dialog.locator('#da-wd');
  await weekdays.getByText('сб', { exact: true }).click();
  await weekdays.getByText('пн', { exact: true }).click();
  await dialog.locator('#da-date').fill('2024-02-10');
  const transferred = await submit(page, `/api/employees/${staff.id}/block-change`, 'POST',
    dialog.getByRole('button', { name: 'Провести' }));
  expect(transferred.status()).toBe(200);
  expect(transferred.request().postDataJSON()).toEqual({
    group: 'Пятидневка', date: '2024-02-10', kind: 'week5', value: '', off_weekdays: [0, 6],
  });
  await expect(staff.row.getByRole('cell', { name: 'Пятидневка', exact: true })).toBeVisible();
  await staff.row.click();
  await expect(page.getByRole('dialog')).toContainText('«Пятидневка» — с 10.02.2024');
});

test('увольнение и повторный приём сохраняют оба периода работы и новый цикл', async ({ page, staff }) => {
  const path = `/api/employees/${staff.id}`;
  const dismissal = await openAction(page, staff.row, 'Уволить', 'Увольнение (деактивация)');
  await dismissal.locator('#da-date').fill('2024-03-01');
  const dismissed = await submit(page, `${path}/dismiss`, 'POST', dismissal.getByRole('button', { name: 'Провести' }));
  expect(dismissed.status()).toBe(200);
  await expect(staff.row).toContainText('уволен 01.03.2024');

  const rehire = await openAction(page, staff.row, 'Принять обратно', 'Принять обратно');
  await rehire.locator('#rh-date').fill('2024-03-05');
  await rehire.locator('#rh-group').selectOption('Другие смены');
  await rehire.getByLabel('Цикл', { exact: true }).fill('1/3');
  await rehire.getByLabel('Опорная дата (начало цикла)').fill('2024-03-05');
  const hired = await submit(page, `${path}/rehire`, 'POST', rehire.getByRole('button', { name: 'Принять на работу' }));
  expect(hired.status()).toBe(200);
  expect(hired.request().postDataJSON()).toEqual({
    date: '2024-03-05', position: '', group: 'Другие смены', kind: 'cycle', value: '', cycle: '1/3', anchor: '2024-03-05',
  });
  await expect(staff.row).toContainText('работает');
  await expect(staff.row).toContainText('Другие смены');
  await staff.row.click();
  const card = page.getByRole('dialog');
  await expect(card).toContainText('10.01.2024 — 01.03.2024');
  await expect(card).toContainText('05.03.2024 — настоящее время');
});

test('банк часов проверяет форму, записывает списание и отменяет его с подтверждением', async ({ page, staff }) => {
  const path = `/api/employees/${staff.id}`;
  const dialog = await openAction(page, staff.row, 'Корректировка банка', 'Корректировка банка часов');
  const apply = dialog.getByRole('button', { name: 'Применить корректировку' });
  await apply.click();
  await expect(page.locator('.toast.warn').filter({ hasText: 'Укажите часы — ненулевые' })).toBeVisible();
  await dialog.locator('#ba-hours').fill('-2.5');
  await apply.click();
  await expect(page.locator('.toast.warn').filter({ hasText: 'Укажите причину корректировки' })).toBeVisible();
  const date = await dialog.locator('#ba-date').inputValue();
  const note = 'Исправление тестовой записи';
  await dialog.locator('#ba-note').fill(note);
  await page.route(`**${path}/bank-adjust`, route => route.fulfill({ status: 409, json: { detail: 'Банк занят пересчётом' } }),
    { times: 1 });
  expect((await submit(page, `${path}/bank-adjust`, 'POST', apply)).status()).toBe(409);
  await expect(page.locator('.toast.err')).toContainText('Банк занят пересчётом');
  await expect(dialog.locator('#ba-note')).toHaveValue(note);

  const adjusted = await submit(page, `${path}/bank-adjust`, 'POST', apply);
  expect(adjusted.status()).toBe(200);
  expect(adjusted.request().postDataJSON()).toEqual({ hours: -2.5, date, note });
  await expect(dialog.locator('#ba-list')).toContainText(note);
  await expect(dialog.locator('#ba-list .balance-neg')).toHaveText('-2,5 ч');
  await expect(dialog).toContainText('сейчас +0 ч');

  const remove = dialog.getByTitle('Удалить корректировку');
  page.once('dialog', confirmation => confirmation.dismiss());
  await remove.click();
  await expect(dialog.locator('#ba-list')).toContainText(note);
  page.once('dialog', confirmation => confirmation.accept());
  await remove.click();
  await expect(page.locator('.toast.ok').filter({ hasText: 'Корректировка удалена' })).toBeVisible();
  await expect(dialog.locator('#ba-list')).toHaveText('пока не было');
  await expect(dialog).toContainText('сейчас +0 ч');
});
