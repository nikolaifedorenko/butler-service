import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { click, open } from './visits.mjs';

test.use({ serviceWorkers: 'block' });

const path = '**/api/stays/mine/guests?*';
const mine = page => page.evaluate(async () => {
  const { mineState } = await import('/static/js/modules/stays_mine.js');
  return { tab: mineState.tab, q: mineState.q };
});

async function search(page) {
  const queries = [];
  await page.route(path, r => {
    queries.push(new URL(r.request().url()).searchParams.get('q'));
    return r.fulfill({ json: { rows: [], total: 0 } });
  });
  await open(page, 'mystays');
  await click(page, '[data-mtab=guests]');
  await expect(page.locator('#mg-total')).toBeVisible();
  return queries;
}

test('в режиме сотрудника клавиатура продлевает активность без доступа к управлению сеансами', async ({ page }) => {
  await login(page, 'admin');
  await open(page, 'employees');
  await page.locator('#view-employees tr[data-card]').filter({ hasText: 'Иванов' }).first().click();
  await click(page, '#modal [data-imp]');
  await expect(page.locator('#impersonation-bar')).toBeVisible();
  await page.clock.setFixedTime(new Date(Date.now() + 20_000));
  const [activity] = await Promise.all([
    page.waitForResponse('**/api/auth/sessions/activity', { timeout: 5000 }),
    page.keyboard.press('Tab'),
  ]);
  expect(activity.status()).toBe(200);
  expect((await page.request.get('/api/auth/sessions')).status()).toBe(403);
});

test('возврат из режима сотрудника очищает вкладку и поиск «Моих гостей»', async ({ page }) => {
  await login(page, 'admin');
  await open(page, 'employees');
  await page.locator('#view-employees tr[data-card]').filter({ hasText: 'Иванов' }).first().click();
  await click(page, '#modal [data-imp]');
  await expect(page.locator('#impersonation-bar')).toBeVisible();
  await search(page);
  await Promise.all([page.waitForResponse(path), page.locator('#mg-q').fill('Петров')]);
  expect(await mine(page)).toEqual({ tab: 'guests', q: 'Петров' });
  await click(page, '#stop-impersonation');
  await expect(page.locator('#impersonation-bar')).toBeHidden();
  await expect(page.locator('#view-today.active')).toBeVisible();
  expect(await mine(page)).toEqual({ tab: 'today', q: '' });
});

test('отложенный поиск прежнего пользователя не запускается после очистки разделов', async ({ page }) => {
  await login(page, 'ivanov');
  const queries = await search(page);
  await page.clock.install();
  await page.locator('#mg-q').fill('Сидоров');
  await page.evaluate(async () => (await import('/static/js/app.js')).resetUserViewState());
  await page.clock.fastForward(500);
  expect(await mine(page)).toEqual({ tab: 'today', q: '' });
  expect(queries).toEqual(['']);
});

test('после выхода прежнее уведомление исчезает сразу, без ожидания таймера', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => (await import('/static/js/core.js')).toast('Карточка Иванова', 'warn'));
  await expect(page.locator('#toast-host')).toContainText('Карточка Иванова');
  await click(page, '#logout-btn');
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(await page.locator('#toast-host').textContent()).not.toContain('Карточка Иванова');
});

test('сброс разделов освобождает снимок фонда даже при прежней метке сессии', async ({ page }) => {
  await login(page, 'admin');
  let reads = 0;
  await page.route('**/api/stays/fund', r => r.fulfill({ json: { revision: ++reads } }));
  await page.route('**/api/stays/fund/snapshot?*', r => r.fulfill({ json: {
    units: [], categories: [], flags: [], kinds: [], groups: [],
  } }));
  expect(await page.evaluate(async () => {
    const { staysFund } = await import('/static/js/modules/stays.js');
    const { resetUserViewState } = await import('/static/js/app.js');
    const before = await staysFund(true);
    resetUserViewState();
    const after = await staysFund();
    return [before.revision, after.revision];
  })).toEqual([1, 2]);
});

test('после возврата из режима сотрудника ранее выбранные объекты не готовы к объединению', async ({ page }) => {
  await login(page, 'admin');
  const base = '**/api/stays/fund';
  const version = { id: 13, status: 'draft', rev: 1, valid_from: '2097-01-01' };
  const empty = { units: [], categories: [], flags: [], kinds: [], groups: [] };
  const units = [21, 22].map(id => ({ id, label: 'Дом ' + id, path: [], flags: [] }));
  await page.route(base, r => r.fulfill({ json: { in_production: false } }));
  await page.route(base + '/versions', r => r.fulfill({ json: [version] }));
  await page.route(base + '/snapshot?*', r => r.fulfill({ json: { ...empty, units, version } }));
  await page.route(base + '/draft/diff', r => r.fulfill({ json: empty }));
  const fund = async () => {
    await page.evaluate(async () => (await import('/static/js/modules/settings.js')).settingsOpen('stays_fund'));
    await expect(page.locator('#fund-view')).toHaveValue('draft');
    await click(page, '[data-fund-tab=units]');
  };
  await fund();
  for (const id of [21, 22]) {
    await click(page, '[data-fund-pick="' + id + '"]');
    await expect(page.locator('#fund-merge')).toContainText('(' + (id - 20) + ')');
  }
  await expect(page.locator('#fund-merge')).toBeEnabled();
  await open(page, 'employees');
  await page.locator('#view-employees tr[data-card]').filter({ hasText: 'Иванов' }).first().click();
  await click(page, '#modal [data-imp]');
  await expect(page.locator('#impersonation-bar')).toBeVisible();
  await click(page, '#stop-impersonation');
  await expect(page.locator('#impersonation-bar')).toBeHidden();
  await expect(page.locator('#view-today.active')).toBeVisible();
  await fund();
  await expect(page.locator('#fund-merge')).toBeDisabled();
  await expect(page.locator('[data-fund-pick]:checked')).toHaveCount(0);
});

test('холодный запуск оболочки запрашивает профиль и часы ровно один раз', async ({ page }) => {
  const calls = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (['/api/auth/me', '/api/health'].includes(path)) calls.push(path);
  });
  await Promise.all([page.waitForResponse('**/api/auth/me'), page.waitForResponse('**/api/health'), page.goto('/')]);
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('script[src="/static/js/bootstrap.js"]')).toHaveCount(1);
  await page.evaluate(async () => {
    await import('/static/js/bootstrap.js');
    await import('/static/js/app.js');
  });
  expect(calls.sort()).toEqual(['/api/auth/me', '/api/health']);
});

test('выход очищает состояние разделов и останавливает опрос до нового входа', async ({ page }) => {
  await login(page, 'admin');
  await open(page, 'settings');
  await expect(page.locator('#st-nav [data-st]').first()).toBeVisible();
  await open(page, 'night');
  await page.waitForFunction(() => window.state.timers.length === 1);
  await open(page, 'cars');
  await page.waitForFunction(() => window.state.timers.length === 1);
  const snapshot = () => page.evaluate(async () => {
    const { carsState } = await import('/static/js/modules/cars.js');
    const { nightState } = await import('/static/js/modules/night.js');
    const { settingsUI } = await import('/static/js/modules/settings.js');
    return [!!carsState.data, !!nightState.today, !!settingsUI.screen, window.state.timers.length];
  });
  expect(await snapshot()).toEqual([true, true, true, 1]);
  await click(page, '#logout-btn');
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(await snapshot()).toEqual([false, false, false, 0]);
});
