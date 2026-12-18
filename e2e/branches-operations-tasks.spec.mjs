import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const day = '2026-12-12';
const author = { id: 3, name: 'Крылова' };
const worker = { id: 5, name: 'Андреев' };
const task = { id: 7, title: 'Открыть зал', status: 'todo', author, assignee: worker,
  due_at: day + 'T19:00:00+03:00', can_assign: true, can_progress: true, revision: 1,
  history: [{ id: 1, kind: 'created', actor_name: author.name, at: day + 'T12:00:00+03:00', text: '' }] };
const list = '**/api/tasks?*';
const detail = '**/api/tasks/7';
const people = '**/api/tasks/assignees';
const button = (page, name) => page.locator('#drawer').getByRole('button', { name, exact: true });
const open = page => page.evaluate(async () => { (await import('/static/js/modules/tasks_cards.js')).openTaskDetails(7); });
const form = page => page.evaluate(async () => { (await import('/static/js/modules/tasks_cards.js')).openTaskForm(); });
const go = (page, view = 'tasks') => page.evaluate(view => window.navigate(view), view);
const fail = (r, status = 503) => r.fulfill({ status, json: { detail: 'Повторите позже' } });
const close = page => page.keyboard.press('Escape');

async function setup(page, data = task, user = 'admin') {
  await page.route(list, r => r.fulfill({ json: { today: day, tasks: [data] } }));
  await page.route(detail, r => r.fulfill({ json: data }));
  await page.route(people, r => r.fulfill({ json: [worker] }));
  await page.route('**/api/tasks', r => fail(r));
  await login(page, user);
}

async function held(page, url, action, during, response) {
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await response(r); }, { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(url), action()]);
  try { await during(); }
  finally { gate.resolve(); }
  await (await req.response()).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

test('права на постановку и просмотр проверяются при открытии по номеру', async ({ page }) => {
  await setup(page);
  expect(await page.evaluate(async () => {
    const { requestTask } = await import('/static/js/modules/tasks.js');
    window.state.perms = window.state.perms.filter(k => k !== 'tasks.view');
    const assignmentOnly = requestTask(7);
    window.state.perms = window.state.perms.filter(k => k !== 'tasks.assign');
    return [assignmentOnly, requestTask(-1), requestTask(7)];
  })).toEqual([true, false, false]);
  await form(page);
  await open(page);
  await expect(page.locator('#drawer-backdrop')).toBeHidden();
});

test('после ошибки чтения карточка повторяет запрос, без второго исполнителя переназначение невозможно', async ({ page }) => {
  await setup(page, { ...task, source: { kind: 'event', event_date: day, guest_id: 81 } });
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => !p.startsWith('stays.')); });
  await page.route(detail, r => fail(r), { times: 1 });
  await open(page);
  await button(page, 'Повторить').click();
  await expect(page.locator('.task-history')).toContainText('Задача создана');
  await expect(page.locator('#drawer .task-context')).toContainText('Событие');
  await expect(page.locator('[data-task-source]')).toHaveCount(0);
  await button(page, 'Переназначить').click();
  await expect(page.locator('[data-task-assignee]')).toContainText('Нет других исполнителей');
  await button(page, 'Отмена').click();
  await button(page, 'Переназначить').click();
  await expect(button(page, 'Сохранить исполнителя')).toBeDisabled();
  await page.locator('.task-reassign').evaluate(form => form.requestSubmit());
  await expect(page.locator('.task-reassign')).toBeVisible();
});

test('форма без исполнителей недоступна, с выбранным исполнителем передаёт источник задачи', async ({ page }) => {
  await setup(page);
  await page.route(people, r => r.fulfill({ json: [] }), { times: 1 });
  await form(page);
  await expect(page.locator('#task-create-form select')).toContainText('Нет доступных исполнителей');
  await expect(page.locator('[data-task-create]')).toBeDisabled();
  await page.locator('#task-create-form [name=title]').fill('Без исполнителя');
  await page.locator('#task-create-form [name=due]').fill('2026-12-12T15:00');
  await page.locator('#task-create-form').evaluate(form => form.requestSubmit());
  await expect(page.locator('#task-create-form')).toBeVisible();
  await close(page);
  await page.evaluate(async () => {
    const { openTaskForm } = await import('/static/js/modules/tasks_cards.js');
    openTaskForm({ source: { kind: 'guest', guest_id: 18 } });
  });
  await expect(page.locator('#task-create-form .task-context')).toContainText('Гость');
  await page.locator('#task-create-form [name=title]').fill('Встреча');
  await page.locator('#task-create-form [name=assignee]').selectOption('5');
  await page.locator('#task-create-form [name=due]').fill('2026-12-12T15:00');
  await page.route('**/api/tasks', r => r.fulfill({ json: task }), { times: 1 });
  const [req] = await Promise.all([page.waitForRequest('**/api/tasks'), page.locator('[data-task-create]').click()]);
  expect(req.postDataJSON().source).toEqual({ kind: 'guest', guest_id: 18 });
  await expect(page.locator('#toast-host')).toContainText('Задача создана');
});

test('после переназначения единственной задачи фильтр сбрасывается и фокус возвращается на заголовок', async ({ page }) => {
  await setup(page);
  await go(page);
  const select = page.locator('#view-tasks').getByLabel('Исполнитель');
  await select.selectOption('5');
  await page.locator('[data-team-task="7"]').click();
  await page.route(people, r => r.fulfill({ json: [worker, author] }));
  await button(page, 'Переназначить').click();
  await page.locator('[data-task-assignee]').selectOption('3');
  await page.route(detail, r => r.fulfill({ json: { ...task, assignee: author } }));
  await page.route(list, r => r.fulfill({ json: { today: day, tasks: [] } }));
  await button(page, 'Сохранить исполнителя').click();
  await expect(page.locator('[data-team-task="7"]')).toHaveCount(0);
  await expect(select).toHaveValue('');
  await close(page);
  await expect(page.locator('#tasks-heading')).toBeFocused();
});

for (const failed of [false, true]) {
  const status = failed ? 'ошибка' : 'успех';
  test('после ухода из карточки не возвращается прежняя задача — ' + status, async ({ page }) => {
    await setup(page);
    const response = r => failed ? fail(r) : r.fulfill({ json: task });
    await held(page, detail, () => open(page), () => close(page), response);
    await expect(page.locator('#drawer-backdrop')).toBeHidden();
    await open(page);
    // GET и PATCH идут на один адрес. Перехватываем смену статуса только после загрузки карточки.
    await expect(button(page, 'Выполнить')).toBeEnabled();
    await held(page, detail, () => button(page, 'Выполнить').click(), () => close(page), response);
    await expect(page.locator('#drawer-backdrop')).toBeHidden();
  });
  test('позднее сохранение новой задачи не закрывает другую карточку — ' + status, async ({ page }) => {
    await setup(page);
    await form(page);
    await page.locator('#task-create-form [name=title]').fill('Встреча');
    await page.locator('#task-create-form [name=assignee]').selectOption('5');
    await page.locator('#task-create-form [name=due]').fill('2026-12-12T15:00');
    await held(page, '**/api/tasks', () => page.locator('[data-task-create]').click(), async () => {
      await close(page);
      await open(page);
    }, r => failed ? fail(r) : r.fulfill({ json: task }));
    await expect(page.locator('#drawer-title')).toContainText(task.title);
  });
  test('поздний список исполнителей не открывает закрытую форму — ' + status, async ({ page }) => {
    await setup(page);
    const response = r => failed ? fail(r) : r.fulfill({ json: [author] });
    await held(page, people, () => form(page), () => close(page), response);
    await open(page);
    await held(page, people, () => button(page, 'Переназначить').click(), () => close(page), response);
    await expect(page.locator('#drawer-backdrop')).toBeHidden();
  });
}

test('в личном списке изменение статуса отражается в строке', async ({ page }) => {
  const data = { ...task, can_assign: false };
  await setup(page, data, 'ivanov');
  await page.locator('.task-mine-more').click();
  await page.locator('[data-team-task="7"]').click();
  await expect(button(page, 'Выполнить')).toBeEnabled();
  const updated = { ...data, status: 'done' };
  await page.route(detail, r => r.fulfill({ json: updated }));
  await page.route(list, r => r.fulfill({ json: { today: day, tasks: [updated] } }));
  await button(page, 'Выполнить').click();
  await expect(page.locator('[data-team-task="7"]')).toContainText('Выполнена');
});

test('переход в другой раздел при ошибке смены статуса не возвращает панель задач', async ({ page }) => {
  await setup(page, { ...task, can_assign: false }, 'ivanov');
  await held(page, detail, () => page.locator('[data-my-task-progress]').click(), () => go(page, 'me'), r => fail(r));
  await expect(page.locator('#view-me')).toBeVisible();
});

test('запрос списка задач завершается после ухода без старой ошибки', async ({ page }) => {
  await setup(page);
  await held(page, list, () => go(page), () => go(page, 'today'), r => fail(r));
  await expect(page.locator('#view-today')).toBeVisible();
  await expect(page.locator('#view-tasks')).not.toContainText('Не удалось загрузить');
});

test('повторная проверка задачи после конфликта не открывает закрытую карточку', async ({ page }) => {
  await setup(page);
  await open(page);
  await expect(button(page, 'Выполнить')).toBeEnabled();
  const gate = Promise.withResolvers();
  await page.route(detail, async r => {
    if (r.request().method() === 'PATCH') return fail(r, 409);
    await gate.promise;
    return r.fulfill({ json: task });
  });
  const [req] = await Promise.all([
    page.waitForRequest(r => r.url().endsWith('/api/tasks/7') && r.method() === 'GET'),
    button(page, 'Выполнить').click(),
  ]);
  try { await close(page); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator('#drawer-backdrop')).toBeHidden();
});

test('при отправке статуса переход к гостю заблокирован, фокус остаётся у кнопки закрытия', async ({ page }) => {
  await setup(page, { ...task, source: { kind: 'guest', guest_id: 75 } });
  await open(page);
  await expect(button(page, 'Выполнить')).toBeEnabled();
  const exit = page.locator('#drawer .x');
  await held(page, detail, () => button(page, 'Выполнить').click(), async () => {
    await page.locator('[data-task-source]').click();
    await exit.focus();
  }, r => fail(r));
  await expect(exit).toBeFocused();
  await expect(page.locator('#drawer-title')).toContainText(task.title);
});

test('после перехода к другому действию на экране «Сегодня» ошибка не перехватывает фокус', async ({ page }) => {
  await setup(page, { ...task, can_assign: false }, 'ivanov');
  const trigger = page.locator('[data-my-task-open]');
  // Опрос подписывается после загрузки всех блоков, кнопка задачи может появиться раньше.
  await page.waitForFunction(() => window.state.timers.length > 0);
  const reads = [];
  await page.route(list, r => { reads.push(r.request().url()); return r.fallback(); });
  await held(page, detail, () => page.locator('[data-my-task-progress]').click(), async () => {
    await Promise.all([
      page.waitForResponse('**/api/punches/status'),
      page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))),
    ]);
    await trigger.focus();
  }, r => fail(r));
  expect(reads).toEqual([]);
  await expect(trigger).toBeFocused();
  await expect(page.locator('#today-my-tasks')).toContainText('Повторите позже');
});

test('обновление после конфликта на экране «Сегодня» прекращается при смене раздела', async ({ page }) => {
  await setup(page, { ...task, can_assign: false }, 'ivanov');
  await expect(page.locator('[data-my-task-progress]')).toBeVisible();
  await page.route(detail, r => fail(r, 409));
  await held(page, list, () => page.locator('[data-my-task-progress]').click(), () => go(page, 'me'),
    r => r.fulfill({ json: { tasks: [], today: day } }));
  await expect(page.locator('#view-me')).toBeVisible();
});

test('при отсутствии права на прогресс назначение видно без кнопки смены статуса', async ({ page }) => {
  await setup(page, { ...task, can_progress: false }, 'ivanov');
  await expect(page.locator('[data-my-task-open]')).toBeVisible();
  await expect(page.locator('[data-my-task-progress]')).toHaveCount(0);
});

test('быстрое закрытие карточки при переходе к событию не меняет раздел', async ({ page }) => {
  await setup(page, { ...task, source: { kind: 'event', guest_id: 57, event_date: day } });
  await open(page);
  await page.locator('[data-task-source]').evaluate(async el => {
    const { closeDrawer } = await import('/static/js/core.js');
    el.click();
    closeDrawer();
  });
  await expect(page.locator('#view-today')).toBeVisible();
  await expect(page.locator('#drawer-backdrop')).toBeHidden();
});

test('ошибка источника после закрытия не показывает предупреждение в другом разделе', async ({ page }) => {
  await setup(page, { ...task, source: { kind: 'guest', guest_id: 74 } });
  await page.route('**/api/stays/guests/74/prefs', r => r.fulfill({ json: {} }));
  await open(page);
  await held(page, '**/api/stays/guests/74/card', () => page.locator('[data-task-source]').click(),
    () => close(page), r => fail(r));
  await expect(page.locator('#toast-host')).not.toContainText('Связанная запись недоступна');
});

test.describe('Источник задачи исчезает во время загрузки формы', () => {
  test.use({ serviceWorkers: 'block' });
  for (const failed of [false, true]) {
    test('закрытие окна источника отменяет переход при ' + (failed ? 'ошибке' : 'успехе'), async ({ page }) => {
      const script = '**/static/js/modules/tasks.js';
      if (failed) await page.route(script, r => r.abort('failed'));
      await login(page, 'admin');
      await page.evaluate(async () => {
        const { taskContextAction } = await import('/static/js/modules/task_context.js');
        const { openModal, closeModal } = await import('/static/js/core.js');
        openModal({ title: 'Событие гостя', body: taskContextAction({ kind: 'event', guest_id: 17, event_date: '2026-11-01' }) });
        document.querySelector('#modal .task-context-action').click();
        closeModal();
        try { await import('/static/js/modules/tasks.js'); } catch { /* сбой запроса предусмотрен */ }
      });
      await expect(page.locator('#modal .task-context-action')).toHaveCount(0);
      await expect(page.locator('#toast-host')).not.toContainText('Не удалось открыть форму задачи');
      await expect(page.locator('#drawer-backdrop')).toBeHidden();
    });
  }
});

test('запрос отправки формы во время загрузки исполнителей не изменяет задачу', async ({ page }) => {
  await setup(page);
  await open(page);
  await expect(button(page, 'Переназначить')).toBeEnabled();
  const updates = [];
  await page.route(detail, r => { updates.push(r.request().method()); return fail(r); });
  await held(page, people, () => button(page, 'Переназначить').click(), async () => {
    await expect(page.locator('[data-task-assignee]')).toBeDisabled();
    await page.locator('.task-reassign').evaluate(form => form.requestSubmit());
  }, r => r.fulfill({ json: [author] }));
  await expect(page.locator('[data-task-assignee]')).toBeEnabled();
  expect(updates).toEqual([]);
});

test('после отзыва права назначения фокус из формы возвращается на заголовок личных задач', async ({ page }) => {
  await setup(page);
  await go(page);
  await page.locator('[data-new-task]').click();
  await expect(page.locator('#task-create-form')).toBeVisible();
  const session = await (await page.request.get('/api/auth/me')).json();
  session.permissions = session.permissions.filter(p => p !== 'tasks.assign');
  await page.route('**/api/auth/me', r => r.fulfill({ json: session }), { times: 1 });
  await page.evaluate(async () => { await (await import('/static/js/app.js')).loadPerms(); });
  await go(page);
  await expect(page.locator('#tasks-heading')).toHaveText('Мои задачи');
  await expect(page.locator('[data-new-task]')).toHaveCount(0);
  await close(page);
  await expect(page.locator('#tasks-heading')).toBeFocused();
});

test('неполная карточка без истории показывает задачу и оставляет доступ к комментарию', async ({ page }) => {
  await setup(page, { ...task, history: undefined });
  await open(page);
  await expect(page.locator('#drawer-title')).toHaveText(task.title);
  await expect(page.locator('.task-history')).toBeEmpty();
  await expect(page.locator('.task-comment textarea')).toBeEditable();
});

test.describe('Загрузка несовместимого модуля календаря', () => {
  // Иначе запрос может обслужить кэш оболочки, минуя подмену модуля.
  test.use({ serviceWorkers: 'block' });
  test('несовместимая версия календаря не закрывает текущую задачу', async ({ page }) => {
    // В кэше остался модуль календаря без перехода на выбранную дату.
    const calendar = '**/static/js/modules/guest_events.js';
    let substituted = false;
    await page.route(calendar, route => {
      substituted = true;
      return route.fulfill({ contentType: 'text/javascript', body: 'export {};' });
    });
    await setup(page, { ...task, source: { kind: 'event', event_date: day, guest_id: 81 } });
    await open(page);
    // Модуль уже загружен из index.html к моменту открытия задачи.
    expect(substituted).toBe(true);
    await page.locator('[data-task-source]').click();
    await expect(page.locator('#toast-host')).toContainText('Связанная запись недоступна');
    await expect(page.locator('#drawer-title')).toHaveText(task.title);
    await expect(page.locator('[data-task-source]')).toBeVisible();
  });
});

test('неизвестный источник отображается как текст без команды открытия', async ({ page }) => {
  await setup(page, { ...task, source: { kind: 'other', label: 'Связанная запись' } });
  await open(page);
  await expect(page.locator('.task-context')).toContainText('Связанная запись');
  await expect(page.locator('[data-task-source]')).toHaveCount(0);
});
