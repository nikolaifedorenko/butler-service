import { expect, test } from './fixtures.mjs';
import { ADMIN_PASSWORD, login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });
const rejectContext = page => page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
const expectSignedOut = async page => {
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#app')).toBeHidden();
  await expect(page.locator('#user-name')).toBeEmpty();
};

test('ошибка запроса выхода закрывает прежний экран после проверки сессии', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { subscribeBeforeAuthChange } = await import('/static/js/core.js');
    window.beforeLogout = [];
    subscribeBeforeAuthChange(async () => { window.beforeLogout.push('сбой'); throw new Error('Отказ освобождения'); });
    subscribeBeforeAuthChange(async () => { window.beforeLogout.push('освобождено'); });
  });
  await page.route('**/api/auth/logout', r => r.abort());
  await rejectContext(page);
  await Promise.all([page.waitForResponse('**/api/auth/context'), page.locator('#logout-btn').click()]);
  await expectSignedOut(page);
  expect(await page.evaluate(() => window.beforeLogout)).toEqual(['сбой', 'освобождено']);
});

test('ответ о профиле с устаревшей меткой не открывает прежний экран', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/auth/me', async r => {
    const me = await (await r.fetch()).json();
    await r.fulfill({ json: { ...me, auth_context: 'old-profile' } });
  });
  await rejectContext(page);
  await Promise.all([page.waitForResponse('**/api/auth/context'), page.reload()]);
  await expectSignedOut(page);
});

test('смена сессии во время чтения лимитов не показывает старого пользователя', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/photos/limits', async r => {
    await page.evaluate(() => { document.cookie = 'tt_auth_context=changed; path=/'; });
    await r.fulfill({ json: { photo_max_mb: 5 } });
  });
  await rejectContext(page);
  await Promise.all([page.waitForResponse('**/api/auth/context'), page.reload()]);
  await expectSignedOut(page);
});

test('после переключения профиля недоступный ответ о пользователе вызывает перезагрузку', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/auth/me', r => r.abort(), { times: 1 });
  await Promise.all([
    page.waitForEvent('framenavigated', frame => frame === page.mainFrame()),
    page.evaluate(async () => {
      const { switchImpersonation } = await import('/static/js/app.js');
      const { authContextSnapshot, state } = await import('/static/js/core.js');
      void switchImpersonation({ auth_context: authContextSnapshot().context, user: state.user }, 'today');
    }),
  ]);
  await expect(page.locator('#view-today.active')).toBeVisible();
});

test('после смены пароля во время фоновой проверки не запрашивается прежний профиль', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/auth/change-password', async r => {
    // Метка меняется раньше, чем вкладка получает тело ответа. Проверка в фоне закрывает старую оболочку.
    await page.evaluate(async () => {
      const { authContextIsCurrent, authContextSnapshot } = await import('/static/js/core.js');
      document.cookie = 'tt_auth_context=signed-out; path=/';
      authContextIsCurrent(authContextSnapshot());
    });
    await r.fulfill({ json: { auth_context: 'signed-out' } });
  });
  const reads = [];
  await page.route('**/api/auth/me', r => { reads.push(r.request().method()); return r.abort(); });
  await rejectContext(page);
  await page.locator('#change-pass-btn').click();
  await page.locator('#cp-old').fill(ADMIN_PASSWORD);
  for (const selector of ['#cp-new', '#cp-new2']) await page.locator(selector).fill('test-replacement');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('.toast').filter({ hasText: 'Пароль изменён' })).toBeVisible();
  await expectSignedOut(page);
  expect(reads).toEqual([]);
});
