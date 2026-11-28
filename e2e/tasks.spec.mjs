import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

const today = '2026-11-28';
const assignees = [{ id: 11, name: 'Петрова Анна' }, { id: 12, name: 'Иванов Иван' }];
const author = { id: 1, name: 'Администратор' };
const fixture = (id, title, day, status = 'todo', assignee = assignees[0]) => ({
  id, title, status, assignee, author, description: 'Выполнить до пересменки',
  due_at: day + 'T15:30:00+03:00', overdue: day < today && status !== 'done',
  source: null, can_assign: true, can_progress: true, revision: 1,
  history: [{ id: 1, kind: 'created', at: '2026-11-27T08:00:00+03:00', actor_name: author.name, text: 'Задача создана' }],
});
const taskRows = () => [
  fixture(31, 'Проверить готовность номера', '2026-11-27'),
  fixture(32, 'Согласовать трансфер', today, 'in_progress'),
  fixture(33, 'Подготовить поздравление', '2026-11-30'),
  fixture(34, 'Передать ключи', today, 'done', assignees[1]),
];

async function mockTasks(page, { assign = true, view = true } = {}) {
  const tasks = taskRows();
  const requests = [];
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const data = await response.json();
    const menu = (data.menu || []).filter(item => item.id !== 'tasks');
    const permissions = (data.permissions || []).filter(key => !key.startsWith('tasks.'));
    if (assign) { menu.push({ id: 'tasks', title: 'Задачи', order: 59 }); permissions.push('tasks.assign'); }
    if (view) permissions.push('tasks.view');
    await route.fulfill({ response, json: { ...data, menu, permissions } });
  });
  await page.route(url => url.pathname.startsWith('/api/tasks'), route => {
    const req = route.request(), url = new URL(req.url()), method = req.method();
    const [, , , sub, section] = url.pathname.split('/');
    const body = method === 'GET' ? null : req.postDataJSON();
    requests.push({ path: url.pathname, scope: url.searchParams.get('scope'), method, body });
    if (sub === 'assignees') return route.fulfill({ json: assignees });
    const responseTask = task => ({ ...task, can_assign: assign });
    if (!sub) {
      if (method === 'GET') return route.fulfill({ json: { today, tasks: tasks.map(responseTask) } });
      const created = fixture(35, body.title, body.due_at.slice(0, 10), 'todo', assignees.find(a => a.id === body.assignee_id));
      tasks.push(created);
      return route.fulfill({ json: responseTask(created) });
    }
    const task = tasks.find(t => t.id === Number(sub));
    if (!task) return route.fulfill({ status: 404, json: { detail: 'Задача недоступна' } });
    if (method === 'PATCH') {
      if (body.status) {
        task.status = body.status;
        if (body.status === 'done') task.overdue = false;
      }
      if (body.assignee_id) task.assignee = assignees.find(a => a.id === body.assignee_id);
      task.revision += 1;
    }
    if (section === 'comments') {
      task.history.push({ id: 2, kind: 'comment', at: '2026-11-28T09:00:00+03:00', actor_name: author.name, text: body.text });
    }
    return route.fulfill({ json: responseTask(task) });
  });
  return requests;
}

const team = page => page.locator('#view-tasks');
const nav = page => page.locator('#sidenav').getByRole('button', { name: 'Задачи', exact: true });
const taskPanel = page => page.locator('#drawer');

test('постановщик фильтрует командный список и создаёт задачу с одним исполнителем', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  const list = team(page);
  await expect(list.getByRole('heading', { name: 'Задачи', exact: true })).toBeVisible();
  await expect(list.getByRole('button', { name: /Проверить готовность номера/ })).toBeVisible();
  await list.getByRole('combobox', { name: 'Статус', exact: true }).selectOption('done');
  await expect(list.getByRole('button', { name: /Передать ключи/ })).toBeVisible();
  await expect(list.getByRole('button', { name: /Согласовать трансфер/ })).toHaveCount(0);
  await list.getByRole('combobox', { name: 'Срок', exact: true }).selectOption('overdue');
  await expect(list.getByText('Задач по выбранным фильтрам нет')).toBeVisible();
  await list.getByRole('button', { name: 'Сбросить' }).click();
  await list.getByRole('combobox', { name: 'Исполнитель', exact: true }).selectOption('12');
  await expect(list.getByRole('button', { name: /Передать ключи/ })).toBeVisible();
  await expect(list.getByRole('button', { name: /Проверить готовность номера/ })).toHaveCount(0);
  await list.getByRole('button', { name: 'Сбросить' }).click();

  const create = list.getByRole('button', { name: 'Новая задача' });
  await create.click();
  const form = taskPanel(page);
  await expect(form.getByRole('heading', { name: 'Новая задача' })).toBeVisible();
  await form.getByLabel('Название').fill('Уточнить время выезда');
  await form.getByLabel('Исполнитель').selectOption('12');
  await form.getByLabel('Срок').fill('2026-11-29T17:45');
  await form.getByLabel('Описание').fill('Согласовать с ресепшен.');
  await form.getByRole('button', { name: 'Создать задачу' }).click();
  await expect(form).toBeHidden();
  await expect(create).toBeFocused();
  await expect(list.getByRole('button', { name: /Уточнить время выезда/ })).toBeVisible();
  expect(requests.find(r => r.method === 'POST' && r.path === '/api/tasks').body).toEqual({
    title: 'Уточнить время выезда', assignee_id: 12, due_at: '2026-11-29T17:45', description: 'Согласовать с ресепшен.',
  });
  expect(requests.some(r => r.scope === 'team')).toBe(true);
});

test('карточка показывает историю, сохраняет комментарий и переназначает задачу', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  const trigger = team(page).getByRole('button', { name: /Проверить готовность номера/ });
  await trigger.click();
  const panel = taskPanel(page);
  await expect(panel.getByRole('heading', { name: 'Проверить готовность номера' })).toBeVisible();
  await expect(panel.getByText('Задача создана')).toBeVisible();
  await panel.getByLabel('Комментарий').fill('Готовность подтверждена');
  await panel.getByRole('button', { name: 'Отправить' }).click();
  await expect(panel.getByText('Готовность подтверждена', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: 'Переназначить' }).click();
  await panel.getByLabel('Новый исполнитель').selectOption('12');
  await panel.getByRole('button', { name: 'Сохранить исполнителя' }).click();
  await expect(panel.getByText('Иванов Иван', { exact: true })).toBeVisible();
  expect(requests.some(r => r.path === '/api/tasks/31/comments' && r.body?.text === 'Готовность подтверждена')).toBe(true);
  expect(requests.some(r => r.method === 'PATCH' && r.body?.assignee_id === 12 && r.body?.revision === 1)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
});

test('в мобильном «Сегодня» сотрудник видит только свой список и выполняет задачу', async ({ page }) => {
  const requests = await mockTasks(page, { assign: false });
  await page.setViewportSize({ width: 360, height: 740 });
  await login(page, 'ivanov');
  const own = page.locator('#view-today').getByRole('region', { name: 'Мои задачи' });
  await expect(own.getByRole('heading', { name: 'Мои задачи' })).toBeVisible();
  await expect(own.getByRole('button', { name: 'Проверить готовность номера' })).toBeVisible();
  await expect(own.getByRole('button', { name: 'Согласовать трансфер' })).toBeVisible();
  await expect(own.getByRole('button', { name: 'Передать ключи' })).toHaveCount(0);
  const upcoming = own.getByText('Предстоящие', { exact: false }).first();
  await expect(own.getByRole('button', { name: 'Подготовить поздравление' })).toBeHidden();
  await upcoming.click();
  await expect(own.getByRole('button', { name: 'Подготовить поздравление' })).toBeVisible();

  const row = own.locator('[data-my-task="31"]');
  await row.getByRole('button', { name: 'Взять в работу' }).click();
  await expect(row.getByText('В работе', { exact: true })).toBeVisible();
  await row.getByRole('button', { name: 'Выполнить' }).click();
  await expect(row).toHaveCount(0);
  expect(requests.filter(r => r.method === 'PATCH').map(r => r.body)).toEqual([
    { status: 'in_progress', revision: 1 }, { status: 'done', revision: 2 },
  ]);
  expect(requests.some(r => r.scope === 'mine')).toBe(true);
  expect(requests.some(r => r.scope === 'team')).toBe(false);
  await expect(nav(page)).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  await own.getByRole('button', { name: 'Все мои задачи' }).click();
  await expect(team(page).getByRole('heading', { name: 'Мои задачи' })).toBeVisible();
  await expect(team(page).getByRole('button', { name: /Проверить готовность номера/ })).toBeVisible();
  expect(requests.some(r => r.scope === 'team')).toBe(false);
});

test('переход по идентификатору открывает карточку один раз и показывает отказ для недоступной задачи', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  async function follow(id) {
    return page.evaluate(async wanted => {
      const { requestTask } = await import('/static/js/modules/tasks.js');
      if (!requestTask(wanted)) return false;
      window.navigate('tasks');
      return true;
    }, id);
  }
  expect(await follow(32)).toBe(true);
  await expect(taskPanel(page).getByRole('heading', { name: 'Согласовать трансфер' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(taskPanel(page)).toBeHidden();
  await nav(page).click();
  await expect(team(page).getByRole('button', { name: /Согласовать трансфер/ })).toBeVisible();
  await expect(taskPanel(page)).toBeHidden();
  expect(requests.filter(r => r.path === '/api/tasks/32')).toHaveLength(1);

  expect(await follow(999)).toBe(true);
  await expect(taskPanel(page).getByText('Задача недоступна.')).toBeVisible();
  await expect(taskPanel(page).getByText('Согласовать трансфер')).toHaveCount(0);
});

test('после переназначения задача исчезает из личного блока', async ({ page }) => {
  await mockTasks(page);
  await login(page, 'ivanov');
  const own = page.locator('#view-today').getByRole('region', { name: 'Мои задачи' });
  const trigger = own.getByRole('button', { name: 'Проверить готовность номера' });
  await trigger.click();
  const detail = taskPanel(page);
  await detail.getByRole('button', { name: 'Переназначить' }).click();
  await detail.getByLabel('Новый исполнитель').selectOption('12');
  await detail.getByRole('button', { name: 'Сохранить исполнителя' }).click();
  await expect(detail.getByText('Иванов Иван', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(trigger).toHaveCount(0);
  await expect(own.getByRole('heading', { name: 'Мои задачи' })).toBeFocused();
});

test('переход из палитры закрывает старую карточку даже при запоздавшем ответе', async ({ page }) => {
  await mockTasks(page);
  const requested = Promise.withResolvers();
  const release = Promise.withResolvers();
  await page.route('**/api/tasks/32', async route => {
    requested.resolve();
    await release.promise;
    await route.fallback();
  });
  await login(page, 'admin');
  await nav(page).click();
  await team(page).getByRole('button', { name: /Согласовать трансфер/ }).click();
  await requested.promise;
  try {
    await page.keyboard.press('Control+k');
    await page.locator('#palette-q').fill('Шахматка');
    await page.getByRole('option', { name: /^Шахматка/ }).click();
    await expect(page.locator('#view-stays')).toBeVisible();
    await expect(taskPanel(page)).toBeHidden();
    const detail = page.waitForResponse('**/api/tasks/32');
    release.resolve();
    await (await detail).finished();
    await expect(taskPanel(page)).toBeHidden();
    await expect(page.locator('#app')).not.toHaveJSProperty('inert', true);
  } finally {
    release.resolve();
  }
});
