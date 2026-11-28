import { expect, test } from '@playwright/test';
import { DEMO_PASSWORD, login } from './helpers.mjs';

const task = {
  id: 71, title: 'Подготовить поздравление', description: '', due_at: '2026-11-29T18:00:00',
  status: 'todo', assignee: { id: 2, name: 'Иван Иванов' }, author: { id: 1, name: 'Администратор' },
  overdue: false, source: null, can_assign: false, can_progress: true, revision: 1, history: [],
};

async function stubTask(page) {
  await page.route(url => url.pathname === '/api/tasks', route => route.fulfill({
    json: { tasks: [task], today: '2026-11-28' },
  }));
  await page.route('**/api/tasks/71', route => route.fulfill({ json: task }));
}

const drawer = page => page.getByRole('dialog', { name: task.title, exact: true });

test('ссылка из push открывает задачу в действующей сессии один раз', async ({ page }) => {
  await stubTask(page);
  await login(page, 'ivanov');
  await page.goto('/?task=71');
  await expect(drawer(page)).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  await page.reload();
  await expect(page.locator('#view-today')).toBeVisible();
  await expect(drawer(page)).toBeHidden();
});

test('ссылка из push сохраняется после входа с редиректом', async ({ page }) => {
  await stubTask(page);
  await page.goto('/?task=71');
  await page.locator('#login-username').fill('ivanov');
  await page.locator('#login-password').fill(DEMO_PASSWORD);
  await page.locator('#login-form button[type=submit]').click();
  await expect(drawer(page)).toBeVisible();
});
