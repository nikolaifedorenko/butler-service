import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });

test('серверная ошибка с частичным описанием сохраняет исходные поля и код ответа', async ({ page }) => {
  await login(page, 'admin');
  const payloads = [
    { detail: [{ msg: 'Неверная дата' }, { loc: ['body', 'parts', 1], type: 'unknown' }] },
    { detail: [] }, { detail: { conflict: true } }, { message: 'Нет вложения' }, {},
  ];
  await page.route('**/api/fixture/error/*', r => r.fulfill({ status: 422, json: payloads[Number(r.request().url().split('/').at(-1))] }));
  const result = await page.evaluate(async () => {
    const { api, multipartApi } = await import('/static/js/core.js');
    return Promise.all([0, 1, 2, 3, 4].map(async index => {
      const path = '/api/fixture/error/' + index;
      try { await (index < 3 ? api(path) : multipartApi(path, new FormData())); }
      catch (error) { return [error.statusCode, error.message]; }
    }));
  });
  expect(result).toEqual([[422, 'Неверная дата; parts.1: {"loc":["body","parts",1],"type":"unknown"}'],
    [422, 'Ошибка 422'], [422, '{"conflict":true}'], [422, 'Нет вложения'], [422, 'Ошибка 422']]);
});

test('при прерывании до отправки подсказка для записи предупреждает о повторе действия', async ({ page }) => {
  await login(page, 'admin');
  const requests = [];
  await page.route('**/api/fixture/abort', r => { requests.push(r.request().method()); return r.abort(); });
  const messages = await page.evaluate(async () => {
    const { api } = await import('/static/js/core.js');
    const ctrl = new AbortController();
    ctrl.abort();
    return Promise.all(['HEAD', 'POST'].map(method => api('/api/fixture/abort', { signal: ctrl.signal, method }).catch(e => e.message)));
  });
  expect(messages[0]).toContain('проверьте связь и повторите');
  expect(messages[1]).toContain('действие могло выполниться');
  expect(requests).toEqual([]);
  await expect(page.locator('#loading')).toBeHidden();
});

for (const upload of [true, false]) {
  test('истечение сессии при ' + (upload ? 'загрузке фото' : 'скачивании документа') + ' закрывает экран', async ({ page }) => {
    await login(page, 'admin');
    await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
    await page.route('**/api/fixture/file', r => r.fulfill({ status: 401, json: {} }));
    const message = await page.evaluate(async upload => {
      const { downloadBlob, multipartApi } = await import('/static/js/core.js');
      const url = '/api/fixture/file';
      if (upload) return multipartApi(url, new FormData()).catch(e => e.message);
      await downloadBlob(url, 'report.txt');
      return document.querySelector('#toast-host').textContent;
    }, upload);
    expect(message).toContain('Требуется вход');
    await expect(page.locator('#login-screen')).toBeVisible();
  });
}

test('скачивание документа не выводит служебные поля ошибки', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/fixture/download', r => r.fulfill({ status: 409, json: { detail: { code: 'stale' } } }));
  await page.evaluate(async () => {
    const { downloadBlob } = await import('/static/js/core.js');
    await downloadBlob('/api/fixture/download', 'report.txt');
  });
  await expect(page.locator('#toast-host')).toContainText('Ошибка 409');
});

test('вход со старой ссылкой сообщает об ошибке даже при неполных ответах запуска', async ({ page }) => {
  await page.addInitScript(() => { delete Navigator.prototype.serviceWorker; });
  await page.route('**/api/health', r => r.fulfill({ json: {} }));
  await page.route('**/api/auth/me', r => r.fulfill({ json: { user: null } }));
  await page.goto('/?login_error=unknown');
  await expect(page.locator('#login-error')).toHaveText('Не удалось войти');
  await page.evaluate(() => document.querySelector('#sidenav-fold').click());
  expect(await page.evaluate(() => window.state.appTz)).toBe('');
});

test('форма смены пароля проверяет все три поля до отправки', async ({ page }) => {
  await login(page, 'admin');
  const calls = [];
  await page.route('**/api/auth/change-password', r => { calls.push('write'); return r.abort(); });
  await page.locator('#change-pass-btn').click();
  const button = page.locator('#modal [data-save]');
  const toasts = page.locator('#toast-host');
  await button.click();
  await expect(toasts).toContainText('Введите старый пароль');
  await page.locator('#cp-old').fill('sample');
  await button.click();
  await expect(toasts).toContainText('Новый пароль слишком короткий');
  await page.locator('#cp-new').fill('test-password');
  await button.click();
  await expect(toasts).toContainText('Новый пароль и подтверждение не совпадают');
  expect(calls).toEqual([]);
});

test('модальная форма задачи поверх боковой панели закрывается при переходе', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { openTaskForm } = await import('/static/js/modules/tasks.js');
    const { openDrawer } = await import('/static/js/core.js');
    openDrawer({ title: 'Детали', body: 'Описание' });
    openTaskForm();
  });
  await expect(page.locator('#modal #task-create-form')).toBeVisible();
  await page.evaluate(() => window.navigate('marks'));
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('явное разворачивание панели сохраняется, неизвестный якорь не изменяет раздел', async ({ page }) => {
  await login(page, 'admin');
  const fold = page.locator('#sidenav-fold');
  await fold.click();
  await fold.click();
  await page.reload();
  await expect(page.locator('#view-today.active')).toBeVisible();
  await expect(fold).toHaveAttribute('aria-expanded', 'true');
  await page.evaluate(() => new Promise(resolve => {
    window.addEventListener('hashchange', () => resolve(), { once: true });
    location.hash = 'unknown';
  }));
  await expect(page.locator('#view-today.active')).toBeVisible();
});

test('сверхдлинный номер задачи не открывает чужую карточку при округлении', async ({ page }) => {
  await login(page, 'admin');
  await page.goto('/?task=99999999999999999');
  await expect(page.locator('#view-today.active')).toBeVisible();
  expect(new URL(page.url()).searchParams.has('task')).toBe(false);
});
