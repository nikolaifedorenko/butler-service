import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const day = '2026-12-12';
const task = { id: 7, title: 'Открыть зал', status: 'todo', author: { id: 3, name: 'Крылова' },
  assignee: { id: 5, name: 'Андреев' }, due_at: day + 'T19:00:00+03:00', can_progress: true,
  can_assign: true, revision: 1, history: [], source: { kind: 'guest', guest_id: 57 } };

for (const [title, action] of [
  ['карточка из командного списка', 'team'], ['карточка из «Сегодня»', 'today'],
  ['быстрая смена статуса', 'progress'], ['выполнение', 'Выполнить'],
  ['повтор чтения', 'Повторить'], ['смена исполнителя', 'Переназначить'], ['открытие гостя', 'source'],
]) {
  test('действие после смены сессии в другой вкладке не выполняется — ' + title, async ({ page }) => {
    const mine = action === 'today' || action === 'progress';
    await page.route('**/api/tasks?*', r => r.fulfill({ json: { today: day, tasks: [task] } }));
    await page.route('**/api/tasks/7', r => r.fulfill(action === 'Повторить' ? { status: 503, json: {} } : { json: task }));
    await login(page, mine ? 'ivanov' : 'admin');
    let trigger;
    if (mine) trigger = page.locator(action === 'today' ? '[data-my-task-open]' : '[data-my-task-progress]');
    else {
      await page.evaluate(() => window.navigate('tasks'));
      trigger = page.locator('[data-team-task="7"]');
      if (action !== 'team') {
        await trigger.click();
        trigger = action === 'source' ? page.locator('[data-task-source]')
          : page.locator('#drawer').getByRole('button', { name: action, exact: true });
      }
    }
    await expect(trigger).toBeVisible();
    await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
    const requests = [];
    page.on('request', r => {
      const path = new URL(r.url()).pathname;
      if (path.startsWith('/api/tasks/') || path.startsWith('/api/stays/guests/')) requests.push(path);
    });
    await trigger.evaluate(button => {
      document.cookie = 'tt_auth_context=rotated; path=/';
      button.click();
    });
    await expect(page.locator('#login-screen')).toBeVisible();
    await expect(page.locator('#drawer-backdrop')).toBeHidden();
    expect(requests).toEqual([]);
  });
}
