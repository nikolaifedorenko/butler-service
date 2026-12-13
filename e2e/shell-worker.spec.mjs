import { expect, test } from './fixtures.mjs';

test.use({ serviceWorkers: 'allow' });

async function installed(page) {
  await page.goto('/');
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
  return page.context().serviceWorkers().find(w => w.url().endsWith('/sw.js'));
}

test('работник принимает только идентификатор задачи, уведомления не содержат её текста', async ({ page }) => {
  const worker = await installed(page);
  // Вызовы системных уведомлений и открытия окон перехватываются внутри тестового браузера.
  const result = await worker.evaluate(async () => {
    const notifications = [], windows = [];
    let closed = 0;
    self.registration.showNotification = async (title, options) => notifications.push({ title, ...options });
    self.clients.openWindow = async url => windows.push(url);
    async function deliver(type, properties) {
      const pending = [];
      const event = Object.assign(new Event(type), properties, { waitUntil: promise => pending.push(promise) });
      self.dispatchEvent(event);
      await Promise.all(pending);
    }
    const invalid = [null, {}, { task_id: 0 }, { task_id: -1 }, { task_id: '21' }, { task_id: 1.5 },
      { task_id: Number.MAX_SAFE_INTEGER + 1 }, { task_id: 21, text: 'Только для исполнителя' }];
    await deliver('push', { data: null });
    await deliver('push', { data: { json: () => JSON.parse('{') } });
    for (const payload of [...invalid, { task_id: 21 }]) {
      await deliver('push', { data: { json: () => payload } });
      await deliver('notificationclick', { notification: { data: payload, close: () => closed++ } });
    }
    return { notifications, windows, closed, attempts: invalid.length + 1 };
  });
  expect(result.notifications).toEqual([{ title: 'Новая задача', icon: '/static/icons/icon-192.png', tag: 'task:21', data: { task_id: 21 } }]);
  expect(result.closed).toBe(result.attempts);
  expect(result.windows).toEqual([new URL('/?task=21', page.url()).href]);
});

test('потеря сети при навигации и обновлении статики оставляет кэш доступным', async ({ page }) => {
  const worker = await installed(page);
  const result = await worker.evaluate(async () => {
    const original = self.fetch;
    const requests = [];
    self.fetch = async request => {
      requests.push(new URL(request.url).pathname);
      throw new TypeError('Нет соединения');
    };
    try {
      const load = async (path, mode) => {
        const request = { method: 'GET', url: new URL(path, location.origin).href, mode };
        let response;
        const event = Object.assign(new Event('fetch'), {
          request: mode === 'navigate' ? request : new Request(request.url), respondWith(value) { response = value; },
        });
        self.dispatchEvent(event);
        return (await response)?.text();
      };
      const html = await load('/?task=21', 'navigate');
      const js = await load('/static/js/core.js', 'same-origin');
      await load('/api/auth/me', 'same-origin');
      return { login: html.includes('login-form'), script: js?.includes('durationRu'), requests };
    } finally { self.fetch = original; }
  });
  expect(result).toEqual({ login: true, script: true, requests: ['/', '/static/js/core.js'] });
});

test('новая версия предлагает обновление только после установки при активном контроллере', async ({ page }) => {
  await page.goto('/api/health');
  await page.evaluate(() => caches.open('tt-obsolete').then(cache => cache.put('/', new Response('Прежняя оболочка'))));
  await installed(page);
  expect(await page.evaluate(() => caches.keys())).not.toContain('tt-obsolete');
  await page.addInitScript(() => {
    const installing = Object.assign(new EventTarget(), { state: 'installing' });
    const registration = Object.assign(new EventTarget(), { installing });
    navigator.serviceWorker.register = async () => registration;
    window.updateWorker = state => {
      if (state === 'installing') registration.dispatchEvent(new Event('updatefound'));
      installing.state = state;
      installing.dispatchEvent(new Event('statechange'));
    };
  });
  await page.reload();
  await expect(page.locator('#login-screen')).toBeVisible();
  await page.evaluate(() => window.updateWorker('installing'));
  const message = page.locator('#toast-host').getByText('Доступна новая версия приложения — обновите страницу');
  await expect(message).toHaveCount(0);
  await page.evaluate(() => window.updateWorker('installed'));
  await expect(message).toBeVisible();
});

test('ответ 503 при навигации не заменяет последнюю доступную копию приложения', async ({ page }) => {
  const worker = await installed(page);
  const result = await worker.evaluate(async () => {
    const fetch = self.fetch;
    const cache = await caches.open((await caches.keys())[0]);
    const open = caches.open;
    const writes = [];
    const put = cache.put.bind(cache);
    cache.put = (...args) => {
      const write = put(...args);
      writes.push(write);
      return write;
    };
    // Ждём всех фоновых записей этого запроса, не полагаясь на задержку таймера.
    caches.open = async () => cache;
    let status = 200;
    self.fetch = async () => new Response(status === 200 ? 'Обновлённая оболочка' : 'Ошибка прокси', { status });
    async function load(request) {
      let response;
      self.dispatchEvent(Object.assign(new Event('fetch'), {
        request, respondWith(value) { response = value; },
      }));
      const network = await response;
      await Promise.all(writes);
      return { status: network.status, cached: await (await cache.match(request.url))?.text() };
    }
    try {
      const navigation = { url: location.origin + '/', mode: 'navigate', method: 'GET' };
      const ok = await load(navigation);
      status = 503;
      return [ok, await load(navigation), await load(new Request(location.origin + '/static/missing.js'))];
    } finally {
      self.fetch = fetch;
      caches.open = open;
    }
  });
  expect(result).toEqual([
    { status: 200, cached: 'Обновлённая оболочка' },
    { status: 503, cached: 'Обновлённая оболочка' },
    { status: 503, cached: undefined },
  ]);
});
