import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { signOutAfterResponse } from './branches-operations-session.mjs';

const configURL = '**/api/task-push/config';
const subscriptionURL = '**/api/task-push/subscription';
const enable = page => page.locator('#push-test').getByRole('button', { name: 'Включить уведомления о задачах' });
const disable = page => page.locator('#push-test').getByRole('button', { name: 'Отключить уведомления о задачах' });
const message = (page, text) => expect(page.locator('#push-test [role=status]')).toContainText(text);
const key = 'BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA';

async function mount(page, options = {}) {
  const calls = [];
  await login(page, 'ivanov');
  await page.route(configURL, r => r.fulfill({ json: { enabled: true, public_key: key } }));
  await page.route(subscriptionURL, r => { calls.push(r.request().method()); return r.fulfill({ status: 204 }); });
  if (options.signOut) await signOutAfterResponse(page, options.signOut);
  await page.evaluate(async ({ options: o, key }) => {
    const { mountTaskPush } = await import('/static/js/modules/task_push.js');
    const { authContextSnapshot } = await import('/static/js/core.js');
    const endpoint = 'https://push.example.test/current';
    const storage = 'butler.task-push.v1';
    if (o.bound) localStorage.setItem(storage, JSON.stringify({ context: authContextSnapshot().context,
      active: o.bound === 'active', endpoint, publicKey: key }));
    const delay = async stage => {
      if (o.wait === stage) await new Promise(resolve => { window.releasePush = resolve; });
    };
    let reads = 0;
    const subscription = {
      endpoint: o.foreign ? 'https://push.example.test/previous' : endpoint,
      toJSON() { return { endpoint: this.endpoint, keys: { auth: 'sample', p256dh: 'sample' } }; },
      async unsubscribe() {
        await delay('unsubscribe');
        window.unsubscribed = true;
        return !o.refuse;
      },
    };
    const registration = { pushManager: o.noManager ? undefined : {
      async getSubscription() {
        await delay(++reads === 1 ? 'read' : 'reread');
        return o.gone && reads > 1 ? null : subscription;
      },
      async subscribe() { throw new Error('Не требуется при повторном использовании'); },
    } };
    Object.defineProperty(window, 'Notification', { configurable: true, value: {
      permission: o.permission || 'granted',
      async requestPermission() { await delay('permission'); return 'granted'; },
    } });
    window.PushManager = function () {};
    Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: {
      get ready() { return delay('ready').then(() => registration); },
      async getRegistration() { return registration; },
    } });
    const host = document.createElement('div');
    host.id = 'push-test';
    document.querySelector('#view-today').prepend(host);
    mountTaskPush(host);
  }, { options, key });
  return calls;
}

test('действующая подписка сохраняется при повторном открытии без запроса разрешения', async ({ page }) => {
  const calls = await mount(page, { bound: 'active' });
  await message(page, 'включены в этой сессии');
  await page.evaluate(async () => {
    const { mountTaskPush } = await import('/static/js/modules/task_push.js');
    const old = document.querySelector('#push-test');
    const next = old.cloneNode(false);
    old.replaceWith(next);
    mountTaskPush(next);
  });
  await message(page, 'включены в этой сессии');
  expect(calls).toEqual([]);
});

test('при запрете браузера кнопка подключения неактивна', async ({ page }) => {
  const calls = await mount(page, { permission: 'denied' });
  await message(page, 'Разрешите уведомления');
  await expect(enable(page)).toBeDisabled();
  expect(calls).toEqual([]);
});

test('недоступный менеджер подписок не мешает отзыву сохранённой привязки', async ({ page }) => {
  const calls = await mount(page, { bound: 'active', noManager: true });
  await message(page, 'недоступны');
  await disable(page).click();
  await message(page, 'отключены');
  expect(calls).toEqual(['DELETE']);
});

test('после потери ответа повтор используется с тем же адресом без второй подписки', async ({ page }) => {
  const calls = await mount(page, { bound: 'pending' });
  await message(page, 'Подключите уведомления заново');
  await enable(page).click();
  await message(page, 'включены в этой сессии');
  expect(calls).toEqual(['PUT']);
  expect(await page.evaluate(() => window.unsubscribed)).toBeUndefined();
});

test('неотозванная чужая подписка не привязывается к текущей сессии', async ({ page }) => {
  const calls = await mount(page, { foreign: true, refuse: true });
  await enable(page).click();
  await message(page, 'Не удалось включить');
  expect(calls).toEqual([]);
});

test('отзыв не удаляет более новый адрес из соседней вкладки', async ({ page }) => {
  const calls = await mount(page, { bound: 'active' });
  await message(page, 'включены в этой сессии');
  await page.evaluate(async () => {
    const storage = 'butler.task-push.v1';
    const newer = { ...JSON.parse(localStorage.getItem(storage)), endpoint: 'https://push.example.test/new' };
    localStorage.setItem(storage, JSON.stringify(newer));
    const { pushManager } = await navigator.serviceWorker.ready;
    pushManager.getSubscription = async () => newer;
  });
  await disable(page).click();
  await message(page, 'отключены');
  expect(calls).toEqual(['DELETE']);
  expect(await page.evaluate(() => localStorage.getItem('butler.task-push.v1'))).toContain('/new');
});

for (const [label, options, click] of [
  ['регистрации приложения', { wait: 'ready' }],
  ['проверки сохранённой подписки', { wait: 'read', bound: 'active' }],
  ['запроса разрешения', { wait: 'permission', permission: 'default' }, true],
  ['поиска существующего адреса', { wait: 'read' }, true],
  ['отзыва прежней подписки', { wait: 'unsubscribe', foreign: true }, true],
  ['повторной проверки отзыва', { wait: 'reread', foreign: true, refuse: true, gone: true }, true],
]) {
  test('выход во время ' + label + ' отменяет подключение', async ({ page }) => {
    const calls = await mount(page, options);
    if (click) await enable(page).click();
    await page.waitForFunction(() => typeof window.releasePush === 'function');
    if (click) await enable(page).press('Enter');
    await page.locator('#logout-btn').click();
    await expect(page.locator('#login-screen')).toBeVisible();
    await page.evaluate(async () => { window.releasePush(); await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(calls).toEqual([]);
  });
}

test('отсутствие поддержки Push API блокирует подключение до обращения к серверу', async ({ page }) => {
  await login(page, 'ivanov');
  await page.evaluate(async () => {
    delete window.PushManager;
    const { mountTaskPush } = await import('/static/js/modules/task_push.js');
    const host = document.createElement('div');
    host.id = 'push-test';
    document.querySelector('#view-today').prepend(host);
    mountTaskPush(host);
  });
  await message(page, 'недоступны');
  await expect(enable(page)).toBeDisabled();
});

for (const [label, mode] of [['получении настроек', 'config'], ['подключении', 'enable'], ['отключении', 'disable']]) {
  test('потеря сессии при ' + label + ' не меняет состояние новой сессии', async ({ page }) => {
    let count = 0;
    const gate = Promise.withResolvers();
    const url = mode === 'config' ? configURL : subscriptionURL;
    if (mode === 'config') {
      await login(page, 'ivanov');
      await page.route(url, async r => { count++; await gate.promise; await r.fulfill({ status: 503 }); });
    } else {
      await mount(page, { bound: mode === 'disable' ? 'active' : 'pending' });
      await message(page, mode === 'disable' ? 'включены' : 'заново');
      await page.route(url, async r => { count++; await gate.promise; await r.fulfill({ status: 503 }); });
    }
    const start = mode === 'config' ? () => page.evaluate(async () => {
      const { mountTaskPush } = await import('/static/js/modules/task_push.js');
      const host = document.createElement('div');
      document.querySelector('#view-today').prepend(host);
      mountTaskPush(host);
    }) : () => (mode === 'disable' ? disable(page) : enable(page)).click();
    const [req] = await Promise.all([page.waitForRequest(url), start()]);
    try {
      if (mode === 'disable') await disable(page).press('Enter');
      await page.locator('#logout-btn').click();
      await expect(page.locator('#login-screen')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    expect(count).toBe(1);
    await expect(page.locator('#toast-host')).not.toContainText('уведомления');
  });
}

for (const method of ['GET', 'PUT', 'DELETE']) {
  test('смена сессии после ответа браузеру не меняет подписку — ' + method, async ({ page }) => {
    const calls = await mount(page, {
      bound: method === 'DELETE' ? 'active' : 'pending',
      signOut: '/api/task-push/' + (method === 'GET' ? 'config' : 'subscription'),
    });
    if (method === 'PUT') await enable(page).click();
    if (method === 'DELETE') {
      await message(page, 'включены в этой сессии');
      await disable(page).click();
    }
    await expect(page.locator('#login-screen')).toBeVisible();
    expect(calls).toEqual(method === 'GET' ? [] : [method]);
    expect(await page.evaluate(() => window.unsubscribed)).toBeUndefined();
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('butler.task-push.v1'))?.active))
      .toBe(method === 'DELETE');
  });
}
