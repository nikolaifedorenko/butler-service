import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });

test('отказ хранилища не мешает открыть приложение и повторить сохранение панели', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 812 });
  await page.addInitScript(() => {
    for (const name of ['getItem', 'setItem']) {
      const original = Storage.prototype[name];
      Storage.prototype[name] = function (key, ...args) {
        if (key.startsWith('butler.sidebar.') || (key.startsWith('butler.mobile-tabs.') && !window.allowTabs)) {
          throw new DOMException('Запись запрещена', 'SecurityError');
        }
        return original.call(this, key, ...args);
      };
    }
  });
  await login(page, 'admin');
  await page.locator('#mobile-sections').click();
  await page.getByRole('button', { name: 'Настроить панель' }).click();
  const save = page.locator('#modal [data-save]');
  await save.click();
  await expect(page.locator('#toast-host')).toContainText('Не удалось сохранить настройки панели');
  await expect(save).toBeVisible();
  await page.evaluate(() => { window.allowTabs = true; });
  await save.click();
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('сбой загрузчика раздела оставляет кнопку повторного открытия', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { registerModule } = await import('/static/js/registry.js');
    let first = true;
    registerModule({ views: { retry: () => {
      if (first) { first = false; throw new Error('Сбой загрузки'); }
      document.querySelector('#view-retry').textContent = 'Загрузка завершена';
    } } });
    window.navigate('retry');
  });
  const view = page.locator('#view-retry');
  await expect(view).toContainText('Раздел не загрузился');
  await view.getByRole('button', { name: 'Повторить' }).click();
  await expect(view).toHaveText('Загрузка завершена');
});

test('необработанное отклонение обещания сообщает о необходимости проверить результат', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(() => {
    window.dispatchEvent(new PromiseRejectionEvent('unhandledrejection', {
      promise: Promise.resolve(), reason: new Error('Обрыв после отправки'),
    }));
  });
  await expect(page.locator('#toast-host')).toContainText('Не удалось завершить действие. Обновите страницу и проверьте результат.');
});

test('недоступный модуль задач оставляет подсказку и позволяет открыть другой раздел', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/static/js/modules/tasks.js', r => r.abort());
  await page.goto('/?task=37');
  await expect(page.locator('#toast-host')).toContainText('Не удалось открыть задачу');
  await expect(page.locator('#view-today.active')).toContainText('Раздел недоступен');
  await page.evaluate(() => window.navigate('stays'));
  await expect(page.locator('#view-stays.active .sb-grid')).toBeVisible();
});

test('неполный источник поиска отклоняется, сбой одного источника не скрывает остальные', async ({ page }) => {
  await login(page, 'admin');
  const invalid = await page.evaluate(async () => {
    const { registerPaletteProvider } = await import('/static/js/registry.js');
    const valid = { id: 'fixture', search: () => [{ title: 'Независимый результат' }], activate: item => window.toast(item.title) };
    const rejected = [null, { id: 'missing' }, { id: 'missing', search() {} }].map(provider => {
      try { registerPaletteProvider(provider); return false; } catch (e) { return e instanceof TypeError; }
    });
    registerPaletteProvider({ ...valid, id: 'broken', search() { throw new Error('Источник недоступен'); } });
    registerPaletteProvider({ ...valid, id: 'empty', search: () => null });
    registerPaletteProvider(valid);
    return rejected;
  });
  expect(invalid).toEqual([true, true, true]);
  await page.keyboard.press('Control+k');
  await page.locator('.palette input').fill('Независимый результат');
  await page.locator('.palette-item').filter({ hasText: 'Независимый результат' }).click();
  await expect(page.locator('#toast-host')).toContainText('Независимый результат');
});

test('без справочников доступен стартовый экран, при повторной загрузке сохраняются типы документов', async ({ page }) => {
  await page.route('**/api/employees', r => r.abort(), { times: 1 });
  await login(page, 'admin');
  await expect(page.locator('#toast-host')).toContainText('Справочники не загрузились');
  await page.route('**/api/docs/kinds', r => r.abort());
  const result = await page.evaluate(async () => {
    const { loadDirectory } = await import('/static/js/app.js');
    window.state.docKinds = [{ code: 'existing' }];
    await loadDirectory();
    return window.state.docKinds;
  });
  expect(result).toEqual([{ code: 'existing' }]);
});

test('при ошибке чтения прав предыдущие разрешения и меню сбрасываются', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/auth/me', r => r.abort());
  const state = await page.evaluate(async () => {
    const { loadPerms } = await import('/static/js/app.js');
    const hadPermissions = window.state.perms.length > 0;
    await loadPerms();
    return { hadPermissions, menu: window.state.menu, perms: window.state.perms, screens: window.state.settingsScreens };
  });
  expect(state).toEqual({ hadPermissions: true, menu: [], perms: [], screens: [] });
});
