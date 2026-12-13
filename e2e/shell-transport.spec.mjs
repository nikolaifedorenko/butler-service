import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });

test('длительность округляется до минут и учитывает склонение часов', async ({ page }) => {
  await page.goto('/');
  const values = await page.evaluate(async () => {
    const { durationRu } = await import('/static/js/core.js');
    return [-1, 59.6, 90, 120, 660, 1260, 1370].map(durationRu);
  });
  expect(values).toEqual(['0 минут', '1 час', '1 ч 30 мин', '2 часа', '11 часов', '21 час', '22 ч 50 мин']);
});

test('ответ прокси без JSON не раскрывает разметку при загрузке файла и чтении данных', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/fixture/*', route => route.fulfill({
    status: Number(new URL(route.request().url()).pathname.split('/').at(-1)), contentType: 'text/html', body: '<h1>proxy</h1>',
  }));
  const errors = await page.evaluate(async () => {
    const { api, multipartApi } = await import('/static/js/core.js');
    const error = e => ({ message: e.message, status: e.statusCode });
    return Promise.all([multipartApi('/api/fixture/413', new FormData()).catch(error), api('/api/fixture/502').catch(error)]);
  });
  expect(errors).toEqual([{ message: 'Файл слишком большой для загрузки', status: 413 }, { message: 'Ошибка 502', status: 502 }]);
});

test('обрыв сети и тайм-аут загрузки освобождают индикатор и не повторяют запрос', async ({ page }) => {
  await login(page, 'admin');
  const calls = [];
  const delayed = Promise.withResolvers();
  await page.route('**/api/fixture/*', async route => {
    const name = new URL(route.request().url()).pathname.split('/').at(-1);
    calls.push(name);
    if (name === 'delay') await delayed.promise;
    await route.abort('connectionfailed');
  });
  const result = await page.evaluate(async () => {
    const { api, multipartApi } = await import('/static/js/core.js');
    const error = e => e.message;
    return [
      await api('/api/fixture/read').catch(error),
      await multipartApi('/api/fixture/photo', new FormData()).catch(error),
      await multipartApi('/api/fixture/delay', new FormData(), { timeout: 500 }).catch(error),
    ];
  }).finally(() => delayed.resolve());
  const message = 'Не удалось связаться с сервером — проверьте связь и повторите';
  expect(result).toEqual([message, message, 'Загрузка не завершилась вовремя — проверьте связь']);
  expect(calls).toEqual(['read', 'photo', 'delay']);
  await expect(page.locator('#loading')).toBeHidden();
});

test('при отсутствии сети запрос сообщает об отключении', async ({ page, context }) => {
  await login(page, 'admin');
  await context.setOffline(true);
  try {
    await page.waitForFunction(() => !navigator.onLine);
    const message = await page.evaluate(async () => {
      const { api } = await import('/static/js/core.js');
      return api('/api/fixture/offline').catch(e => e.message);
    });
    expect(message).toBe('Нет подключения к интернету — действие не выполнено');
  } finally {
    await context.setOffline(false);
  }
});
