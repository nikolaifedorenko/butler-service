import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

const roles = [
  { code: 'admin', title: 'Администратор' },
  { code: 'manager', title: 'Менеджер' },
  { code: 'supervisor', title: 'Супервайзер' },
  { code: 'employee', title: 'Сотрудник' },
  { code: 'porter', title: 'Портье' },
];
const defaultRules = [
  { from_role: 'manager', to_role: 'supervisor' },
  { from_role: 'manager', to_role: 'employee' },
  { from_role: 'supervisor', to_role: 'employee' },
];
const view = page => page.locator('#view-access');
const openAccess = page => page.evaluate(() => window.navigate('access'));
const openRules = page => view(page).getByRole('button', { name: 'Правила задач' }).click();

async function withRulesPermission(page) {
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const me = await response.json();
    return route.fulfill({ response, json: { ...me, permissions: [...new Set([...me.permissions, 'tasks.rules'])] } });
  });
}

test('администратор меняет направления роли и сохраняет только выбранные правила', async ({ page }) => {
  await withRulesPermission(page);
  let stored = defaultRules;
  let sent;
  await page.route('**/api/tasks/rules', route => {
    if (route.request().method() === 'PUT') {
      sent = route.request().postDataJSON();
      stored = sent.rules;
    }
    return route.fulfill({ json: { roles, rules: stored } });
  });
  await login(page, 'admin');
  await openAccess(page);
  await openRules(page);

  const matrix = view(page).getByRole('table', { name: 'Кто кому может назначать задачи' });
  const managerEmployee = matrix.getByRole('checkbox', { name: 'Менеджер → Сотрудник' });
  const porterSelf = matrix.getByRole('checkbox', { name: 'Портье → Портье' });
  const save = view(page).getByRole('button', { name: 'Сохранить правила' });
  await expect(matrix.getByRole('rowheader', { name: 'Администратор', exact: true })).toHaveCount(0);
  await expect(managerEmployee).toBeChecked();
  await expect(porterSelf).not.toBeChecked();
  await expect(save).toBeDisabled();
  await managerEmployee.uncheck();
  await porterSelf.check();
  await save.click();
  await expect(save).toBeDisabled();
  expect(sent).toEqual({ rules: [defaultRules[0], defaultRules[2], { from_role: 'porter', to_role: 'porter' }] });

  await view(page).getByRole('button', { name: 'Роли', exact: true }).click();
  await openRules(page);
  await expect(porterSelf).toBeChecked();
  await expect(managerEmployee).not.toBeChecked();
});

test('ошибку загрузки можно повторить, ошибка сохранения оставляет выбранные роли', async ({ page }) => {
  await withRulesPermission(page);
  let readFailed = true;
  let writeFailed = true;
  await page.route('**/api/tasks/rules', route => {
    if (route.request().method() === 'GET') {
      if (readFailed) return route.fulfill({ status: 503, json: { detail: 'Нет связи' } });
      return route.fulfill({ json: { roles, rules: defaultRules } });
    }
    if (writeFailed) return route.fulfill({ status: 409, json: { detail: 'Правила изменились' } });
    return route.fulfill({ json: { roles, ...route.request().postDataJSON() } });
  });
  await login(page, 'admin');
  await openAccess(page);
  await openRules(page);
  await expect(view(page).getByText('Не удалось загрузить правила задач.')).toBeVisible();
  readFailed = false;
  await view(page).getByRole('button', { name: 'Повторить' }).click();
  const target = view(page).getByRole('checkbox', { name: 'Портье → Сотрудник' });
  await target.check();
  const save = view(page).getByRole('button', { name: 'Сохранить правила' });
  await save.click();
  await expect(view(page).getByText('Правила изменились')).toBeVisible();
  await expect(target).toBeChecked();
  await expect(save).toBeEnabled();

  writeFailed = false;
  await save.click();
  await expect(save).toBeDisabled();
  await expect(target).toBeChecked();
});

test('роль сотрудника не открывает правила даже при предоставленном праве', async ({ page }) => {
  await withRulesPermission(page);
  let requests = 0;
  page.on('request', request => { if (request.url().endsWith('/api/tasks/rules')) requests++; });
  await login(page, 'ivanov');
  await openAccess(page);
  await expect(view(page).getByRole('heading', { name: 'Права доступа' })).toBeVisible();
  await expect(view(page).getByRole('button', { name: 'Правила задач' })).toHaveCount(0);
  expect(requests).toBe(0);
});

test('матрица доступна с клавиатуры на узком экране без прокрутки страницы вбок', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await withRulesPermission(page);
  await page.route('**/api/tasks/rules', route => route.fulfill({ json: { roles, rules: defaultRules } }));
  await login(page, 'admin');
  await openAccess(page);
  await openRules(page);
  const matrix = view(page).getByRole('table', { name: 'Кто кому может назначать задачи' });
  await expect(matrix).toBeVisible();
  const last = matrix.getByRole('checkbox', { name: 'Портье → Портье' });
  await last.focus();
  await last.press('Space');
  await expect(last).toBeChecked();
  await expect(last).toBeFocused();
  const dimensions = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(dimensions[0]).toBeLessThanOrEqual(dimensions[1]);
});
