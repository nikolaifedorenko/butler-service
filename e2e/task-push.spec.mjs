import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const CONFIG = '**/api/task-push/config';
const SUBSCRIPTION = '**/api/task-push/subscription';

async function fixture(page, { enabled = true, permission = 'granted', foreignEndpoint, holdSubscription, configGate } = {}) {
  const calls = [];
  await page.addInitScript(({ result, foreignEndpoint, holdSubscription }) => {
    let subscription = null, issued = 0;
    let permission = 'default';
    window.permissionCalls = [];
    window.unsubscribedPush = [];
    const makeSubscription = endpoint => ({
      endpoint,
      toJSON: () => ({ endpoint, keys: { p256dh: 'example-public', auth: 'example-auth' } }),
      async unsubscribe() { window.unsubscribedPush.push(endpoint); subscription = null; return true; },
    });
    if (foreignEndpoint) subscription = makeSubscription(foreignEndpoint);
    Object.defineProperty(window, 'Notification', { configurable: true, value: {
      get permission() { return permission; },
      requestPermission() {
        window.permissionCalls.push(navigator.userActivation.isActive);
        permission = result;
        return Promise.resolve(result);
      },
    } });
    window.PushManager = function () {};
    const registration = {
      addEventListener() {},
      pushManager: {
        async getSubscription() { return subscription; },
        async subscribe() {
          if (holdSubscription) await new Promise(resolve => { window.resumePushSubscription = resolve; });
          const endpoint = 'https://push.example.test/subscription-' + ++issued;
          subscription = makeSubscription(endpoint);
          return subscription;
        },
      },
    };
    Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: {
      ready: Promise.resolve(registration),
      register: async () => registration,
      getRegistration: async () => registration,
    } });
  }, { result: permission, foreignEndpoint, holdSubscription });
  await page.route(CONFIG, async route => {
    await configGate;
    return route.fulfill({ json: {
      enabled, public_key: enabled ? 'BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA' : null,
    } });
  });
  await page.route(SUBSCRIPTION, route => {
    calls.push([route.request().method(), route.request().postDataJSON()]);
    return route.fulfill({ status: 204 });
  });
  await login(page, 'ivanov');
  return calls;
}

async function mount(page) {
  await page.evaluate(async () => {
    const { mountTaskPush } = await import('/static/js/modules/task_push.js');
    const host = document.createElement('div');
    host.id = 'task-push-fixture';
    document.querySelector('#view-today.active').prepend(host);
    mountTaskPush(host);
  });
  return page.locator('#task-push-fixture');
}

test('подписка на задачи требует нажатия, а отключение удаляет адрес подписки', async ({ page }) => {
  let releaseConfig;
  const held = new Promise(resolve => { releaseConfig = resolve; });
  const calls = await fixture(page, { configGate: held });
  const section = await mount(page);
  const enable = section.getByRole('button', { name: 'Включить уведомления о задачах' });
  await expect(enable).toBeDisabled();
  expect(await page.evaluate(() => window.permissionCalls)).toEqual([]);
  releaseConfig();
  await expect(enable).toBeEnabled();
  await enable.click();
  const disable = section.getByRole('button', { name: 'Отключить уведомления о задачах' });
  await expect(disable).toBeEnabled();
  expect(await page.evaluate(() => window.permissionCalls)).toEqual([true]);
  expect(calls).toEqual([['PUT', {
    endpoint: 'https://push.example.test/subscription-1', keys: { p256dh: 'example-public', auth: 'example-auth' },
  }]]);
  await disable.click();
  await expect(enable).toBeEnabled();
  expect(calls.at(-1)).toEqual(['DELETE', { endpoint: 'https://push.example.test/subscription-1' }]);
  expect(await page.evaluate(async () => (await navigator.serviceWorker.ready).pushManager.getSubscription())).toBeNull();
});

test('выключенный сервис позволяет пользоваться задачами без запроса разрешения', async ({ page }) => {
  const calls = await fixture(page, { enabled: false });
  const section = await mount(page);
  await expect(section.getByText('Уведомления о задачах недоступны.')).toBeVisible();
  await expect(section.getByRole('button', { name: 'Включить уведомления о задачах' })).toBeDisabled();
  expect(await page.evaluate(() => window.permissionCalls)).toEqual([]);
  expect(calls).toEqual([]);
});

test('имитация сотрудника не предлагает подписку или запрос разрешения', async ({ page }) => {
  const calls = await fixture(page);
  await page.evaluate(() => { window.state.user = { ...window.state.user, impersonated: true }; });
  const section = await mount(page);
  await expect(section.getByRole('button', { name: 'Включить уведомления о задачах' })).toBeDisabled();
  expect(await page.evaluate(() => window.permissionCalls)).toEqual([]);
  expect(calls).toEqual([]);
});

test('чужая подписка в браузере заменяется только по явному согласию', async ({ page }) => {
  const foreignEndpoint = 'https://push.example.test/another-session';
  const calls = await fixture(page, { foreignEndpoint });
  const section = await mount(page);
  const enable = section.getByRole('button', { name: 'Включить уведомления о задачах' });
  await expect(enable).toBeEnabled();
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual([]);
  expect(calls).toEqual([]);
  await enable.click();
  await expect(section.getByRole('button', { name: 'Отключить уведомления о задачах' })).toBeEnabled();
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual([foreignEndpoint]);
  expect(calls[0][1].endpoint).not.toBe(foreignEndpoint);
});

test('браузерная подписка, полученная после выхода, не привязывается к аккаунту', async ({ page }) => {
  const calls = await fixture(page, { holdSubscription: true });
  const section = await mount(page);
  await section.getByRole('button', { name: 'Включить уведомления о задачах' }).click();
  await page.waitForFunction(() => typeof window.resumePushSubscription === 'function');
  await page.locator('#logout-btn').click();
  await expect(page.locator('#login-screen')).toBeVisible();
  await page.evaluate(async () => {
    window.resumePushSubscription();
    await new Promise(resolve => setTimeout(resolve, 0));
  });
  expect(await page.evaluate(() => localStorage.getItem('butler.task-push.v1'))).toBeNull();
  expect(calls).toEqual([]);
});

test('после ошибки отзыва подписку можно отключить повторно', async ({ page }) => {
  const calls = await fixture(page);
  const section = await mount(page);
  await section.getByRole('button', { name: 'Включить уведомления о задачах' }).click();
  const disable = section.getByRole('button', { name: 'Отключить уведомления о задачах' });
  await expect(disable).toBeEnabled();
  await page.route(SUBSCRIPTION, route => route.fulfill({ status: 503 }), { times: 1 });
  await disable.click();
  await expect(section.getByText('Не удалось отключить уведомления. Попробуйте ещё раз.')).toBeVisible();
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual([]);
  await disable.click();
  await expect(section.getByText('Уведомления о задачах отключены.')).toBeVisible();
  expect(calls.at(-1)).toEqual(['DELETE', { endpoint: 'https://push.example.test/subscription-1' }]);
});

test('service worker показывает только общее уведомление и открывает ссылку на задачу в новом окне', async () => {
  const listeners = new Map(), notices = [], opened = [];
  let closed = 0;
  runInNewContext(await readFile(new URL('../static/sw.js', import.meta.url), 'utf8'), {
    URL,
    self: {
      addEventListener: (name, listener) => listeners.set(name, listener),
      registration: { scope: 'https://butler.example/', showNotification: async (...args) => { notices.push(args); } },
      clients: { openWindow: async url => { opened.push(url); } },
    },
  });
  expect(listeners.has('push')).toBe(true);
  expect(listeners.has('notificationclick')).toBe(true);
  const event = async (type, properties) => {
    let waiting;
    listeners.get(type)({ ...properties, waitUntil: work => { waiting = work; } });
    await waiting;
  };
  await event('push', { data: { json: () => ({ task_id: 321 }) } });
  expect(notices).toHaveLength(1);
  expect(notices[0][0]).toBe('Новая задача');
  expect(notices[0][1].data).toEqual({ task_id: 321 });
  expect(Object.keys(notices[0][1])).not.toContain('body');
  for (const payload of [null, { task_id: '321' }, { task_id: -1 }, { task_id: 1.5 },
    { task_id: Number.MAX_SAFE_INTEGER + 1 }, { task_id: 321, title: 'Частная информация' }]) {
    await event('push', { data: { json: () => payload } });
  }
  await event('push', { data: { json() { throw new SyntaxError('invalid'); } } });
  expect(notices).toHaveLength(1);
  await event('notificationclick', { notification: { data: { task_id: 321 }, close() { closed++; } } });
  await event('notificationclick', { notification: { data: { url: 'https://other.example/' }, close() { closed++; } } });
  expect(opened).toEqual(['https://butler.example/?task=321']);
  expect(closed).toBe(2);
});

test('после смены ключа уведомления переподключаются по явному нажатию', async ({ page }) => {
  const endpoint = 'https://push.example.test/old-key';
  const calls = await fixture(page, { foreignEndpoint: endpoint });
  await page.evaluate(async previousEndpoint => {
    const { authContextSnapshot } = await import('/static/js/core.js');
    localStorage.setItem('butler.task-push.v1', JSON.stringify({
      context: authContextSnapshot().context, endpoint: previousEndpoint, active: true, publicKey: 'old-key',
    }));
  }, endpoint);
  const section = await mount(page);
  const enable = section.getByRole('button', { name: 'Включить уведомления о задачах' });
  await expect(enable).toBeEnabled();
  await expect(section.getByText('Подключите уведомления заново.')).toBeVisible();
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual([]);
  await enable.click();
  await expect(section.getByText('Уведомления о задачах включены в этой сессии.')).toBeVisible();
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual([endpoint]);
  expect(calls).toHaveLength(1);
  expect(calls[0][0]).toBe('PUT');
  expect(calls[0][1].endpoint).not.toBe(endpoint);
});

for (const [reason, response] of [
  ['отказ сервера', { status: 503 }],
  ['повреждённый ключ', { json: { enabled: true, public_key: '%%%' } }],
  ['неполный ключ', { json: { enabled: true, public_key: 'BAAA' } }],
  ['нет ключа', { json: { enabled: true, public_key: null } }],
]) {
  test('подписка недоступна без корректных настроек — ' + reason, async ({ page }) => {
    const calls = await fixture(page);
    await page.route(CONFIG, route => route.fulfill(response));
    const section = await mount(page);
    await expect(section.getByRole('status')).toContainText('недоступны');
    await expect(section.getByRole('button')).toBeDisabled();
    expect(await page.evaluate(() => window.permissionCalls)).toEqual([]);
    expect(calls).toEqual([]);
  });
}

for (const permission of ['default', 'denied']) {
  test('после ' + (permission === 'denied' ? 'запрета' : 'отмены') + ' браузер не привязывает подписку к сеансу', async ({ page }) => {
    const calls = await fixture(page, { permission });
    const section = await mount(page);
    const enable = section.getByRole('button', { name: 'Включить уведомления о задачах' });
    await enable.click();
    if (permission === 'denied') {
      await expect(enable).toBeDisabled();
      await expect(section.getByRole('status')).toContainText('в настройках браузера');
    } else {
      await expect(enable).toBeEnabled();
      await enable.click();
      expect(await page.evaluate(() => window.permissionCalls)).toEqual([true, true]);
    }
    expect(calls).toEqual([]);
    expect(await page.evaluate(() => localStorage.getItem('butler.task-push.v1'))).toBeNull();
  });
}

test('при потере ответа на включение уведомлений можно отозвать неподтверждённую подписку', async ({ page }) => {
  const calls = await fixture(page);
  await page.route(SUBSCRIPTION, route => route.abort('failed'), { times: 1 });
  const section = await mount(page);
  const [sent] = await Promise.all([
    page.waitForRequest(SUBSCRIPTION), section.getByRole('button', { name: 'Включить уведомления о задачах' }).click(),
  ]);
  expect(sent.method()).toBe('PUT');
  await expect(section.getByRole('status')).toContainText('Не удалось включить');
  await section.getByRole('button', { name: 'Отключить уведомления о задачах' }).click();
  await expect(section.getByRole('status')).toContainText('отключены');
  expect(calls).toEqual([['DELETE', { endpoint: sent.postDataJSON().endpoint }]]);
  expect(await page.evaluate(() => window.unsubscribedPush)).toEqual(['https://push.example.test/subscription-1']);
  expect(await page.evaluate(() => localStorage.getItem('butler.task-push.v1'))).toBeNull();
});
