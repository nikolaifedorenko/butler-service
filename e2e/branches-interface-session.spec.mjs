import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });

const me = '**/api/auth/me';
const context = '**/api/auth/context';
const registered = '#view-today.active';
const loggedOut = '#login-screen';
const leave = page => page.evaluate(async () => (await import('/static/js/core.js')).publishAuthContext());
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

test('при пустом меню нет быстрых вкладок и кнопки их настройки', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 812 });
  await login(page, 'admin');
  await page.route(me, async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, permissions: [], menu: [], user: { ...data.user, name: '' } } });
  });
  await page.reload();
  await expect(page.locator(registered)).toBeVisible();
  await expect(page.locator('.today-hello')).not.toContainText(',');
  await expect(page.locator('.today-shortcuts')).toHaveCount(0);
  await page.locator('#mobile-sections').click();
  await expect(page.locator('#drawer .nav-item')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Настроить панель' })).toHaveCount(0);
});

test('новый пункт меню без иконки виден, уход мыши не мешает клавиатурному фокусу', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { applyMe } = await import('/static/js/app.js');
    applyMe({ menu: [{ id: 'custom', title: 'Отчёты' }] });
    window.navigate('today');
  });
  const button = page.locator('#sidenav [data-view=custom]');
  await expect(button).toContainText('Отчёты');
  await button.hover();
  await page.keyboard.press('Tab');
  await button.focus();
  await page.mouse.move(700, 300);
  await expect(button).toBeFocused();
});

test('незаполненные справочники оставляют пустые коллекции', async ({ page }) => {
  await login(page, 'admin');
  for (const path of ['docs/kinds', 'shift-types/tabel-codes']) {
    await page.route('**/api/' + path, r => r.fulfill({ json: {} }));
  }
  await page.route('**/api/photos/limits', r => r.fulfill({ json: null }));
  const data = await page.evaluate(async () => {
    const { loadDirectory } = await import('/static/js/app.js');
    const { state, loadMediaLimits, mediaHint } = await import('/static/js/core.js');
    await loadDirectory();
    const before = mediaHint();
    await loadMediaLimits();
    return [state.docKinds, state.docPlaceholders, state.tabelCodes, before === mediaHint()];
  });
  expect(data).toEqual([[], {}, [], true]);
});

test('потеря сессии во время чтения справочника не открывает стартовый экран', async ({ page }) => {
  await login(page, 'admin');
  const gate = Promise.withResolvers();
  const pending = '**/api/employees';
  await page.route(pending, async r => { await gate.promise; return r.fulfill({ json: [] }); });
  const [req] = await Promise.all([page.waitForRequest(pending), page.reload({ waitUntil: 'domcontentloaded' })]);
  try { await leave(page); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await expect(page.locator(loggedOut)).toBeVisible();
  await expect(page.locator('#app')).toBeHidden();
});

test('опоздавшие права другого профиля не заменяют права текущего', async ({ page }) => {
  await login(page, 'admin');
  await page.route(me, r => r.fulfill({ json: { auth_context: 'другая-сессия', permissions: [] } }));
  const same = await page.evaluate(async () => {
    const { loadPerms } = await import('/static/js/app.js');
    const before = window.state.perms;
    await loadPerms();
    return before === window.state.perms;
  });
  expect(same).toBe(true);
  const gate = Promise.withResolvers();
  await page.route(me, async r => { await gate.promise; return r.abort(); });
  const [request] = await Promise.all([page.waitForRequest(me), page.evaluate(async () => {
    window.refreshPermissions = (await import('/static/js/app.js')).loadPerms();
  })]);
  try { await leave(page); } finally { gate.resolve(); }
  await page.evaluate(() => window.refreshPermissions);
  await expect.poll(() => request.failure()).not.toBeNull();
  await expect(page.locator(loggedOut)).toBeVisible();
});

for (const result of ['cookie', 'logout', 'offline']) {
  test('новая метка сессии при проверке прежней, результат ' + result, async ({ page }) => {
    await login(page, 'admin');
    const gate = Promise.withResolvers();
    await page.route(context, async r => {
      await gate.promise;
      return result === 'offline' ? r.abort() : r.fulfill({ status: 401, json: {} });
    });
    await Promise.all([page.waitForRequest(context), page.evaluate(async () => {
      const core = await import('/static/js/core.js');
      window.validation = core.expireAuthContext(core.authContextSnapshot());
    })]);
    try {
      if (result === 'cookie') await page.evaluate(() => { document.cookie = 'tt_auth_context=next; path=/'; });
      else await leave(page);
    } finally { gate.resolve(); }
    await page.evaluate(() => window.validation);
    await expect(page.locator(loggedOut)).toBeVisible();
    await expect(page.locator('#app')).toBeHidden();
  });
}

test('запоздалая смена профиля отклоняется по метке или после ответа сервера', async ({ page }) => {
  await login(page, 'admin');
  const session = await page.evaluate(async () => {
    const { authContextSnapshot } = await import('/static/js/core.js');
    return { auth_context: authContextSnapshot().context, user: window.state.user };
  });
  const result = await page.evaluate(async () => {
    const { switchImpersonation } = await import('/static/js/app.js');
    return switchImpersonation({ auth_context: 'retired' }, 'today');
  });
  expect(result).toBe(false);
  await page.route(me, r => r.fulfill({ json: { auth_context: 'another' } }), { times: 1 });
  await Promise.all([page.waitForEvent('framenavigated', f => f === page.mainFrame()), page.evaluate(async s => {
    const { switchImpersonation } = await import('/static/js/app.js');
    void switchImpersonation(s, 'today');
  }, session)]);
  await expect(page.locator(registered)).toBeVisible();
});

test('выход во время переключения профиля не восстанавливает старую вкладку', async ({ page }) => {
  await login(page, 'admin');
  const gate = Promise.withResolvers();
  await page.route(me, async r => { await gate.promise; await r.abort(); });
  await Promise.all([page.waitForRequest(me), page.evaluate(async () => {
    const { switchImpersonation } = await import('/static/js/app.js');
    const { authContextSnapshot } = await import('/static/js/core.js');
    window.switching = switchImpersonation({ auth_context: authContextSnapshot().context, user: window.state.user }, 'today');
  })]);
  try { await leave(page); } finally { gate.resolve(); }
  expect(await page.evaluate(() => window.switching)).toBe(false);
  await expect(page.locator(loggedOut)).toBeVisible();
});

test('выход на другой вкладке во время загрузки профиля отменяет запуск приложения', async ({ page }) => {
  await login(page, 'admin');
  const gate = Promise.withResolvers();
  await page.route(me, async r => {
    const data = await (await r.fetch()).json();
    await gate.promise;
    return r.fulfill({ json: data });
  });
  const [req] = await Promise.all([page.waitForRequest(me), page.reload({ waitUntil: 'domcontentloaded' })]);
  try { await leave(page); } finally { gate.resolve(); }
  await (await req.response()).finished();
  await settle(page);
  await expect(page.locator(loggedOut)).toBeVisible();
  await expect(page.locator('#app')).toBeHidden();
});

test('опрос видимого раздела останавливается в скрытой вкладке', async ({ page }) => {
  await login(page, 'admin');
  await page.clock.install();
  await page.evaluate(async () => {
    const { poll } = await import('/static/js/app.js');
    window.count = 0;
    poll('marks', () => window.count++, 500);
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.clock.fastForward(1500);
  expect(await page.evaluate(() => window.count)).toBe(0);
});

test('справочник без кодов не препятствует повторному открытию редактора смены', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/shift-types/tabel-codes', r => r.fulfill({ json: {} }));
  await page.evaluate(async () => {
    const { loadDirectory } = await import('/static/js/app.js');
    const { closeModal } = await import('/static/js/core.js');
    const { shiftModal } = await import('/static/js/modules/dicts.js');
    await loadDirectory();
    await shiftModal();
    closeModal();
    await shiftModal();
  });
  await expect(page.locator('#modal')).toContainText('Новая смена');
});
