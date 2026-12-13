import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const day = '2026-12-12';
const task = { id: 7, title: 'Открыть зал', status: 'todo', author: { id: 3, name: 'Крылова' },
  assignee: { id: 5, name: 'Андреев' }, due_at: day + 'T19:00:00+03:00', can_progress: true,
  can_assign: false, revision: 1, history: [] };
const detail = '**/api/tasks/7';
const list = '**/api/tasks?*';
const go = (page, view) => page.evaluate(view => window.navigate(view), view);

for (const view of ['tasks', 'today']) {
  test('повторное открытие раздела сохраняет новый список после действий в прежней карточке — ' + view, async ({ page }) => {
    const selector = view === 'tasks' ? '[data-team-task="7"]' : '[data-my-task-open]';
    let rows = [task];
    let reads = 0;
    await page.route(list, r => { reads++; return r.fulfill({ json: { today: day, tasks: rows } }); });
    await page.route(detail, r => r.fulfill({ json: r.request().method() === 'GET' ? task : { ...task, status: 'done' } }));
    await login(page, 'ivanov');
    await expect(page.locator('[data-my-task-open]')).toBeVisible();
    if (view === 'tasks') await go(page, view);
    await page.locator(selector).click();
    const complete = page.locator('#drawer').getByRole('button', { name: 'Выполнить' });
    await expect(complete).toBeVisible();
    rows = [{ ...task, id: 8, title: 'Закрыть зал' }];
    await go(page, view);
    const updated = page.locator('#view-' + view).getByText('Закрыть зал', { exact: true });
    await expect(updated).toBeAttached();
    const before = reads;
    await complete.click();
    await expect(page.locator('#drawer [data-task-detail-status]')).toContainText('Выполнена');
    await page.keyboard.press('Escape');
    await expect(page.locator('#drawer-backdrop')).toBeHidden();
    await expect(updated).toBeVisible();
    expect(reads).toBe(before);
  });
}

for (const [view, url, user, response, stale] of [
  ['cars', '**/api/cars', 'admin', { json: { cars: [] } }, 'Парк пока пуст'],
  ['night', '**/api/night/today', 'admin', { json: { available: false, note: 'Смена ещё не открыта' } }, 'Смена ещё не открыта'],
  ['tasks', list, 'admin', { json: { today: day, tasks: [task] } }, task.title],
  ['today', list, 'ivanov', { status: 503, json: {} }, 'Не удалось загрузить мои задачи'],
]) {
  test('ответ после смены раздела не обновляет старый экран — ' + view, async ({ page }) => {
    if (view === 'today') await page.route(list, r => r.fulfill({ json: { today: day, tasks: [task] } }));
    await login(page, user);
    if (view === 'today') {
      await expect(page.locator('[data-my-task-open]')).toBeVisible();
      await go(page, 'night');
    }
    await page.route('**/api/cars/meta', r => r.fulfill({ json: { can_use: true } }));
    const gate = Promise.withResolvers();
    await page.route(url, async r => { await gate.promise; await r.fulfill(response); }, { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(url), go(page, view)]);
    try {
      await go(page, 'me');
      await expect(page.locator('#view-me')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('#view-' + view)).not.toContainText(stale);
  });
}
