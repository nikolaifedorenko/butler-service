import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const staff = { id: 90752, active: true, full_name: 'Тестовый Сотрудник', role: 'employee',
  subdivision: 'Служба размещения', department_id: 371, department: 'Гостиница', schedule_group: 'Смена 1' };
const path = '**/api/employees/' + staff.id;
const directory = '**/api/employees?include_deleted=true';
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const openCard = page => page.evaluate(async id => {
  const { openEmployeeCard } = await import('/static/js/modules/employees.js');
  await openEmployeeCard(id);
}, staff.id);

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/employees/**', r => fail(r, 'Незапланированное обращение к карточке'));
  await page.route(directory, r => r.fulfill({ json: [staff] }));
  await page.route(path + '/history', r => r.fulfill({ json: { positions: [], blocks: [], bank_now: -3,
    bank_adjustments: [{ id: 77, hours: -3, date: '2026-11-01', note: 'Исправление', author: 'Тест' }] } }));
});

test('карточка из другого раздела повторяет загрузку и обновляет справочник после подтверждения удаления', async ({ page }) => {
  await page.route(directory, r => fail(r, 'Сбой загрузки карточки'), { times: 1 });
  await openCard(page);
  await toast(page, 'Сбой загрузки карточки');
  await openCard(page);
  const view = await page.evaluate(() => window.state.view);
  const requests = [];
  await page.route(path + '/delete', r => {
    requests.push(r.request().method());
    return r.fulfill({ json: { ok: true } });
  });
  await page.locator('#modal [data-delete]').click();
  await expect(page.locator('#modal')).toContainText(staff.full_name);
  expect(requests).toEqual([]);
  await Promise.all([
    page.waitForResponse('**/api/employees'),
    page.waitForResponse('**/api/presence/board'),
    page.locator('#modal [data-yes]').click(),
  ]);
  await toast(page, 'Сотрудник удалён из активных списков');
  expect(requests).toEqual(['POST']);
  await expect(page.locator('#view-' + view)).toBeVisible();
});

test('отказ повторного приёма оставляет выбранные дату и должность', async ({ page }) => {
  await page.route(directory, r => r.fulfill({ json: [{ ...staff, active: false, dismissed_at: '2026-11-02' }] }));
  await page.route(path + '/rehire', r => fail(r, 'Приём недоступен'));
  await openCard(page);
  await page.locator('#modal [data-rehire]').click();
  await page.locator('#rh-date').fill('2026-12-01');
  await page.locator('#rh-position').fill('Батлер');
  await page.locator('#modal [data-ok]').click();
  await toast(page, 'Приём недоступен');
  await expect(page.locator('#rh-date')).toHaveValue('2026-12-01');
  await expect(page.locator('#rh-position')).toHaveValue('Батлер');
});

test('отказ удаления корректировки оставляет строку банка часов', async ({ page }) => {
  await page.route(path + '/bank-adjustments/77', r => fail(r, 'Корректировка недоступна'));
  await openCard(page);
  await page.locator('#modal [data-bank]').click();
  page.once('dialog', dialog => dialog.accept());
  await page.locator('[data-del-adj="77"]').click();
  await toast(page, 'Корректировка недоступна');
  await expect(page.locator('#ba-list')).toContainText('Исправление');
});

test('недоступные справочники не стирают департамент и службу при изменении телефона', async ({ page }) => {
  await openCard(page);
  await page.route('**/api/departments', r => fail(r, 'Департаменты недоступны'));
  await page.route('**/api/subdivisions', r => fail(r, 'Службы недоступны'));
  await page.route('**/api/employees/suggest-genitive', r => fail(r, 'Склонение недоступно'));
  await page.route(path, r => fail(r, 'Сохранение остановлено'));
  await page.locator('#modal [data-edit]').click();
  await page.locator('#e-gen-suggest').click();
  await toast(page, 'Склонение недоступно');
  await page.locator('#e-phone').fill('1234567');
  const [request] = await Promise.all([page.waitForRequest(path), page.locator('#modal [data-save]').click()]);
  expect(request.postDataJSON()).toMatchObject({ phone: '1234567', department_id: staff.department_id, subdivision: staff.subdivision });
  await expect(page.locator('#e-dep')).toHaveValue(String(staff.department_id));
  await expect(page.locator('#e-dep')).toBeDisabled();
  await expect(page.locator('#modal')).toContainText('Список департаментов не загрузился');
});

test('редактор показывает действующую службу и сохраняет прежнюю вне списка', async ({ page }) => {
  await page.route('**/api/subdivisions', r => r.fulfill({ json: [{ name: 'Служба приёма' }] }));
  await openCard(page);
  await page.locator('#modal [data-edit]').click();
  await expect(page.locator('#e-subdiv')).toHaveValue(staff.subdivision);
  await page.locator('#e-subdiv').selectOption('Служба приёма');
  await expect(page.locator('#e-subdiv')).toHaveValue('Служба приёма');
});

test('после запрета копирования одноразовый пароль можно скопировать повторно', async ({ page }) => {
  await page.evaluate(async () => {
    const { initialPasswordModal } = await import('/static/js/modules/employees.js');
    let denied = true;
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
      async writeText(text) {
        if (denied) { denied = false; throw new Error('Запрещено'); }
        window.copiedTestValue = text;
      },
    } });
    initialPasswordModal({ full_name: 'Тест', username: 'test-copy', initial_password: 'test-value' });
  });
  await page.locator('#modal [data-copy]').click();
  await toast(page, 'Не удалось скопировать');
  await expect(page.locator('#ip-pass')).toHaveText('test-value');
  await page.locator('#modal [data-copy]').click();
  await toast(page, 'Пароль скопирован');
  expect(await page.evaluate(() => window.copiedTestValue)).toBe('test-value');
});
