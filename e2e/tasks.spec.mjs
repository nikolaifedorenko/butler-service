import { expect, test } from './fixtures.mjs';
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

const reject = (route, status, detail) => route.fulfill({ status, json: { detail } });

test('после отзыва прав раздел задач не оставляет предыдущий список на экране', async ({ page }) => {
  await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  await expect(team(page).locator('[data-team-task="31"]')).toBeVisible();
  await page.evaluate(async () => {
    const { MODULE_VIEWS } = await import('/static/js/registry.js');
    window.state.perms = window.state.perms.filter(key => !key.startsWith('tasks.'));
    MODULE_VIEWS.tasks();
  });
  await expect(team(page)).toContainText('Задачи недоступны');
  await expect(team(page).locator('[data-team-task]')).toHaveCount(0);
  await expect(team(page).locator('[data-new-task]')).toHaveCount(0);
});

test('неполный ответ командного списка позволяет повторить запрос и отфильтровать по сроку', async ({ page }) => {
  await mockTasks(page);
  await page.route('**/api/tasks?scope=team', r => r.fulfill({ json: { tasks: [] } }), { times: 1 });
  await login(page, 'admin');
  await nav(page).click();
  const list = team(page);
  await expect(list).toContainText('Не удалось загрузить задачи');
  await list.getByRole('button', { name: 'Повторить' }).press('Enter');
  await expect(list.locator('#tasks-heading')).toBeFocused();
  const due = list.getByRole('combobox', { name: 'Срок' });
  await due.selectOption('upcoming');
  await expect(list.locator('.task-row-title')).toHaveText(['Подготовить поздравление']);
  await due.selectOption('today');
  await expect(list.locator('.task-row-title')).toHaveText(['Согласовать трансфер', 'Передать ключи']);
});

test('после ошибки на экране «Сегодня» постановщик открывает сначала свои задачи, затем командные', async ({ page }) => {
  await mockTasks(page);
  await page.route('**/api/tasks?scope=mine&active_only=true', r => reject(r, 503, 'Нет связи'), { times: 1 });
  await login(page, 'ivanov');
  const own = page.locator('#today-my-tasks');
  await own.getByRole('button', { name: 'Повторить загрузку задач' }).press('Space');
  await expect(own.locator('h3')).toBeFocused();
  await expect(own.locator('[data-my-task="31"]')).toBeVisible();
  await own.getByRole('button', { name: 'Все мои задачи' }).click();
  const list = team(page);
  await expect(list.locator('[data-team-task="31"]')).toBeVisible();
  await expect(list.getByLabel('Исполнитель')).toHaveCount(0);
  const [request] = await Promise.all([
    page.waitForRequest('**/api/tasks?scope=team'), list.getByRole('button', { name: 'Командные задачи' }).click(),
  ]);
  expect(request.method()).toBe('GET');
  await expect(list.getByLabel('Исполнитель')).toBeVisible();
});

test('ошибка статуса сохраняет действие, а конфликт обновляет список на «Сегодня»', async ({ page }) => {
  await mockTasks(page, { assign: false });
  await login(page, 'ivanov');
  const own = page.locator('#today-my-tasks');
  const action = own.locator('[data-my-task="31"] [data-my-task-progress]');
  await expect(action).toHaveText('Взять в работу');
  await page.route('**/api/tasks/31', r => reject(r, 422, 'Изменение отклонено'), { times: 1 });
  await action.click();
  await expect(own.getByRole('status')).toContainText('Изменение отклонено');
  await expect(action).toBeFocused();
  await page.route('**/api/tasks/31', r => reject(r, 409, 'Конфликт'), { times: 1 });
  await page.route('**/api/tasks?scope=mine&active_only=true', r => r.fulfill({ json: { today, tasks: [] } }));
  await action.click();
  await expect(own.getByRole('status')).toContainText('Список обновлён');
  await expect(action).toHaveCount(0);
  await expect(own.locator('h3')).toBeFocused();
  await expect(own).toContainText('Срочных задач нет');
});

test('создание задачи сохраняет ввод после сбоя и не отправляет заголовок из пробелов', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  await page.route('**/api/tasks/assignees', r => reject(r, 503, 'Ошибка списка'), { times: 1 });
  await team(page).locator('[data-new-task]').click();
  const panel = taskPanel(page);
  const submit = panel.locator('[data-task-create]');
  await expect(submit).toBeDisabled();
  await panel.getByRole('button', { name: 'Повторить загрузку' }).click();
  const title = panel.getByLabel('Название');
  await title.fill('   ');
  await panel.getByLabel('Исполнитель').selectOption('11');
  await panel.getByLabel('Срок').fill('2026-11-29T12:30');
  await submit.click();
  await expect(panel.getByRole('alert')).toContainText('Введите название');
  await expect(title).toBeFocused();
  expect(requests.filter(r => r.method === 'POST')).toEqual([]);
  await title.fill('  Встретить гостей  ');
  await page.route('**/api/tasks', r => reject(r, 422, 'Перенесите срок'), { times: 1 });
  await submit.click();
  await expect(panel.getByRole('alert')).toContainText('Перенесите срок');
  await expect(title).toHaveValue('  Встретить гостей  ');
  await panel.getByLabel('Срок').fill('2026-11-30T12:30');
  await submit.click();
  await expect(panel).toBeHidden();
  expect(requests.find(r => r.method === 'POST').body).toEqual({
    title: 'Встретить гостей', assignee_id: 11, due_at: '2026-11-30T12:30',
  });
});

test('отказ переназначения и отмена выбора оставляют прежнего исполнителя', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  await team(page).locator('[data-team-task="31"]').click();
  await page.route('**/api/tasks/assignees', r => reject(r, 503, 'Повторите выбор позже'), { times: 1 });
  const panel = taskPanel(page);
  const start = panel.getByRole('button', { name: 'Переназначить' });
  await start.click();
  await expect(panel.getByRole('alert')).toContainText('Повторите выбор позже');
  await start.click();
  await panel.getByLabel('Новый исполнитель').selectOption('12');
  await panel.getByRole('button', { name: 'Отмена' }).click();
  await expect(panel.getByLabel('Новый исполнитель')).toHaveCount(0);
  await expect(panel.locator('dd').first()).toHaveText('Петрова Анна');
  expect(requests.filter(r => r.method === 'PATCH')).toEqual([]);
});

test('после конфликта статуса карточка повторяет изменение с новой ревизией', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  await team(page).locator('[data-team-task="32"]').click();
  const panel = taskPanel(page);
  const reopen = panel.getByRole('button', { name: 'Вернуть в новые' });
  await expect(reopen).toBeVisible();
  const task = { ...fixture(32, 'Согласовать трансфер', today, 'done'), revision: 4 };
  await page.route('**/api/tasks/32', r => r.request().method() === 'PATCH'
    ? reject(r, 409, 'Конфликт') : r.fulfill({ json: task }), { times: 2 });
  await reopen.click();
  await expect(panel.getByRole('alert')).toContainText('Карточка обновлена');
  await expect(panel.locator('[data-task-detail-status]')).toContainText('Выполнена');
  await reopen.click();
  await expect(panel.locator('[data-task-detail-status]')).toContainText('Новая');
  expect(requests.find(r => r.method === 'PATCH').body).toEqual({ status: 'todo', revision: 4 });
});

test('пустой комментарий не отправляется, после отказа текст можно отправить повторно', async ({ page }) => {
  const requests = await mockTasks(page);
  await login(page, 'admin');
  await nav(page).click();
  await team(page).locator('[data-team-task="31"]').click();
  const panel = taskPanel(page);
  const field = panel.getByLabel('Комментарий');
  const send = panel.getByRole('button', { name: 'Отправить' });
  await field.fill('   ');
  await send.click();
  await expect(field).toHaveJSProperty('validationMessage', 'Введите комментарий.');
  await page.route('**/api/tasks/31/comments', r => reject(r, 503, 'Не удалось сохранить'), { times: 1 });
  await field.fill('Связались с гостем');
  await send.click();
  await expect(panel.getByRole('alert')).toContainText('Не удалось сохранить');
  await expect(field).toHaveValue('Связались с гостем');
  await send.click();
  await expect(field).toHaveValue('');
  await expect(panel.locator('.task-history')).toContainText('Связались с гостем');
  expect(requests.filter(r => r.method === 'POST')).toHaveLength(1);
});

test('гость из задачи открывается после повторного нажатия при ошибке чтения', async ({ page }) => {
  await mockTasks(page);
  await login(page, 'admin');
  const source = { kind: 'guest', guest_id: 1, label: 'Профиль гостя' };
  await page.route('**/api/tasks/31', r => r.fulfill({ json: { ...taskRows()[0], source } }));
  await nav(page).click();
  const trigger = team(page).locator('[data-team-task="31"]');
  await trigger.click();
  await page.route('**/api/stays/guests/1/card', r => reject(r, 404, 'Нет профиля'), { times: 1 });
  const link = taskPanel(page).locator('[data-task-source]');
  await link.click();
  await expect(page.locator('#toast-host')).toContainText('Связанная запись недоступна');
  await link.click();
  await expect(taskPanel(page).locator('#gc-prefs')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
});

test('переход к брони сохраняет черновик комментария и фокус после закрытия', async ({ page }) => {
  await mockTasks(page);
  await login(page, 'admin');
  const booking = await page.evaluate(async () => {
    const { api, todayISO } = await import('/static/js/core.js');
    const first = todayISO().slice(0, 7) + '-01';
    return (await api('/api/stays/bookings?' + new URLSearchParams({ first, last: todayISO(), limit: '1' }))).rows[0];
  });
  const source = { kind: 'reservation', reservation_id: booking.id };
  await page.route('**/api/tasks/31', r => r.fulfill({ json: { ...taskRows()[0], source } }));
  await nav(page).click();
  await team(page).locator('[data-team-task="31"]').click();
  const panel = taskPanel(page);
  await panel.getByLabel('Комментарий').fill('Проверить заезд');
  const link = panel.locator('[data-task-source]');
  await link.click();
  await expect(page.getByRole('dialog', { name: 'Бронь ' + booking.number, exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(link).toBeFocused();
  await expect(panel.getByLabel('Комментарий')).toHaveValue('Проверить заезд');
});
