/* Основа интерфейса (шаг 6а): файлы подключаются как ES-модули, точка входа для тестов
   доступна, lit-html экранирует вставки. Сценарии разделов добавляются по мере переноса. */
import { expect, test } from './fixtures.mjs';
import { DEMO_PASSWORD, login, watchErrors } from './helpers.mjs';

test('ссылка и тема обрабатываются синхронно до загрузки модулей оболочки', async ({ page }) => {
  await page.goto('/#invite=synthetic');
  const scripts = await page.$$eval('script[src]', els => els.map(e => ({
    src: e.getAttribute('src').split('?')[0], type: e.type, async: e.async, defer: e.defer,
  })));
  expect(scripts.slice(0, 2)).toEqual([
    { src: '/static/js/security-fragment.js', type: '', async: false, defer: false },
    { src: '/static/js/ui/theme.js', type: '', async: false, defer: false },
  ]);
  expect(scripts.slice(2).every(script => script.type === 'module')).toBe(true);
  expect(new URL(page.url()).hash).toBe('');
  await expect(page.locator('#security-entry input[name=token]')).toHaveValue('synthetic');
  expect(await page.evaluate(() => window.takeSecurityLink())).toBeNull();
  expect(scripts.length).toBeGreaterThan(30);
});

test('вход: форма, оболочка, точка входа для тестов, без ошибок консоли', async ({ page }) => {
  const errors = watchErrors(page);
  await login(page, 'gromova');
  // снаружи видны только имена, которые app.js публикует для тестов; остальное — приватно в модулях
  const hook = await page.evaluate(() => ({
    fn: typeof window.navigate,
    state: typeof window.state?.user?.username,
    hidden: typeof window.settingsUI,
  }));
  expect(hook).toEqual({ fn: 'function', state: 'string', hidden: 'undefined' });
  await expect(page.locator('#nav, nav').first()).toBeVisible();
  expect(errors).toEqual([]);
});

test('неверный пароль: сообщение, оболочка не открывается', async ({ page }) => {
  await page.goto('/');
  await page.locator('#login-username').fill('gromova');
  const wrong = 'wrong-password';
  await page.locator('#login-password').fill(DEMO_PASSWORD === wrong ? 'another-wrong' : wrong);
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/auth/login-form'),
    page.locator('#login-form button[type=submit]').click(),
  ]);
  expect(response.status()).toBe(303);
  await expect(page.locator('#login-error')).toHaveText('Неверный логин или пароль');
  await expect(page.locator('#app')).toHaveClass(/hidden/);
});

test('lit-html: разметка экранирует вставки', async ({ page }) => {
  await page.goto('/');
  const result = await page.evaluate(async () => {
    const { html, render } = await import('/static/js/ui/html.js');
    const host = document.createElement('div');
    const hostile = '<img src=x onerror="window.__pwned=1"><b>';
    render(html`<p class="t">${hostile}</p>`, host);
    document.body.appendChild(host);
    await new Promise(r => setTimeout(r, 50));
    return { text: host.querySelector('.t').textContent, imgs: host.querySelectorAll('img').length,
             pwned: window.__pwned ?? null };
  });
  expect(result).toEqual({ text: '<img src=x onerror="window.__pwned=1"><b>', imgs: 0, pwned: null });
});

test('toast: core.js — настоящий модуль с import, текст экранируется через lit-html', async ({ page }) => {
  const errors = watchErrors(page);
  await login(page, 'gromova');
  const r = await page.evaluate(() => {
    window.toast('<b>жирный</b>', 'warn', ['<i>курсив</i>']);
    const el = document.querySelector('#toast-host .toast.warn');
    return { text: el.textContent, tags: [...el.querySelectorAll('*')].map(e => e.tagName) };
  });
  expect(r.text).toContain('<b>жирный</b>');
  expect(r.text).toContain('<i>курсив</i>');
  expect(r.tags).toEqual(['UL', 'LI']);          // только разметка самого уведомления
  expect(errors).toEqual([]);
});
