import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

test('администратор назначает задачу, батлер выполняет её и результат виден в истории', async ({ page, browser, baseURL }) => {
  const executorContext = await browser.newContext({ baseURL });
  try {
    const executor = await executorContext.newPage();
    await login(executor, 'ivanov');
    const employeeId = await executor.evaluate(() => window.state.user.employee_id);
    expect(employeeId).toBeGreaterThan(0);

    await login(page, 'admin');
    const today = await page.evaluate(async () => {
      const { api } = await import('/static/js/core.js');
      return (await api('/api/tasks?scope=team')).today;
    });
    const title = 'Передать смене план работ ' + Date.now();
    await page.locator('#sidenav [data-view=tasks]').click();
    await page.getByRole('button', { name: 'Новая задача', exact: true }).click();
    const form = page.getByRole('dialog', { name: 'Новая задача', exact: true });
    await form.getByLabel('Название').fill(title);
    await form.getByLabel('Исполнитель').selectOption(String(employeeId));
    await form.getByLabel('Срок').fill(today + 'T23:59');
    await form.getByRole('button', { name: 'Создать задачу' }).click();
    await expect(form).toBeHidden();

    await executor.reload();
    const todayView = executor.locator('#view-today').getByRole('region', { name: 'Мои задачи' });
    await todayView.getByRole('button', { name: title, exact: true }).click();
    const task = executor.getByRole('dialog', { name: title, exact: true });
    await expect(task.getByRole('button', { name: 'Переназначить' })).toHaveCount(0);
    await task.getByRole('button', { name: 'Взять в работу' }).click();
    await expect(task.getByText('В работе', { exact: true })).toBeVisible();
    await task.getByLabel('Комментарий').fill('План передан');
    await task.getByRole('button', { name: 'Отправить' }).click();
    await expect(task.getByText('План передан', { exact: true })).toBeVisible();
    await task.getByRole('button', { name: 'Выполнить' }).click();
    await expect(task.getByText('Выполнена', { exact: true })).toBeVisible();

    await page.reload();
    await page.locator('#sidenav [data-view=tasks]').click();
    await page.locator('#view-tasks').getByRole('button', { name: new RegExp(title) }).click();
    const history = page.getByRole('region', { name: 'История задачи' });
    await expect(history.getByText('План передан', { exact: true })).toBeVisible();
    await expect(history.getByText('Статус · Выполнено', { exact: true })).toBeVisible();
  } finally {
    await executorContext.close();
  }
});
