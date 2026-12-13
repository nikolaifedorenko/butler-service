import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const settings = '**/api/settings';
const response = json => r => r.fulfill({ json });

const narrow = page => page.setViewportSize({ width: 390, height: 812 });
const reload = page => page.evaluate(async () => (await import('/static/js/modules/settings.js')).settingsRenderScreen());

test('пользовательские элементы правил отображают неизвестный уровень и нулевую продолжительность', async ({ page }) => {
  const result = await page.evaluate(async () => {
    const mod = await import('/static/js/modules/settings.js');
    const { html, render } = await import('/static/js/ui/html.js');
    const host = document.createElement('div');
    render(html`${mod.settingsChainView([])}${mod.settingsChainView(null)}${mod.settingsLevelBadgeView(8)}`, host);
    return [mod.settingsSnap(0, 15), mod.settingsHoursText(0), host.textContent.trim(), host.querySelector('.level-badge').title];
  });
  expect(result).toEqual([0, '0 ч', '8', 'Уровень приоритета 8: ']);
});

test('пустой манифест и вызовы до открытия настроек не создают навигацию', async ({ page }) => {
  await page.evaluate(async () => {
    const { applyMe } = await import('/static/js/app.js');
    const { settingsGo, settingsRenderNav, settingsRenderScreen, loadSettings } = await import('/static/js/modules/settings.js');
    settingsRenderNav();
    await settingsRenderScreen();
    applyMe({});
    settingsGo('overview');
    await loadSettings();
  });
  await expect(page.locator('#st-nav')).toHaveCount(0);
  await expect(page.locator('#view-today.active')).toBeVisible();
});

test('после отзыва прав не остаётся открытым содержимое настроек', async ({ page }) => {
  await open(page, 'groups');
  await expect(page.locator('#b-cycle')).toBeVisible();
  await page.evaluate(async () => {
    const mod = await import('/static/js/modules/settings.js');
    (await import('/static/js/app.js')).applyMe({});
    mod.settingsRenderNav();
  });
  await expect(page.locator('#st-pick b')).toHaveText('Обзор');
  await reload(page);
  await expect(page.locator('#st-body')).toBeEmpty();
});

test('отдельный раздел без общего права на настройки не запрашивает реквизиты', async ({ page }) => {
  const calls = [];
  await page.route(settings, r => { calls.push('settings'); return fail(r, 'Нет прав'); });
  await page.route(health, r => { calls.push('health'); return fail(r, 'Нет прав'); });
  await page.evaluate(async () => {
    const { applyMe, navigate } = await import('/static/js/app.js');
    const { registerModule } = await import('/static/js/registry.js');
    registerModule({ screens: { local: { render: host => { host.textContent = 'Разрешённый раздел'; } } } });
    applyMe({ permissions: ['night.edit'], settings_screens: [{ id: 'local', title: 'Панель', perm: 'night.edit' }] });
    navigate('settings');
  });
  await expect(page.locator('#st-body')).toContainText('Разрешённый раздел');
  expect(calls).toEqual([]);
});

for (const mobile of [true, false]) {
  test('внешняя ссылка манифеста из ' + (mobile ? 'мобильного меню' : 'поиска') + ' ведёт к разделу', async ({ page }) => {
    if (mobile) await narrow(page);
    await page.route(health, response({ stats: { rules_upcoming: 3 } }));
    await page.evaluate(async () => {
      const { applyMe } = await import('/static/js/app.js');
      const { api } = await import('/static/js/core.js');
      const me = await api('/api/auth/me');
      me.settings_screens.push({ id: 'link', title: 'Внешняя панель', external: 'today' });
      applyMe(me);
    });
    await open(page, 'groups');
    await expect(page.locator('[data-st="link"]')).toContainText('↗');
    await expect(page.locator('[data-st=calendar] .cnt')).toHaveText('3');
    if (mobile) {
      await click(page, '#st-pick');
      await click(page, '[data-st-pick=link]');
    } else {
      await click(page, '#st-search');
      await page.fill('#sp-q', 'внешняя панел');
      await page.locator('#sp-q').press('End');
      await expect(page.locator('#sp-res')).toContainText('отдельная вкладка приложения');
      await expect(page.locator('#sp-res')).toContainText('↗');
      await page.locator('#sp-q').press('Enter');
    }
    await expect(page.locator('#view-today.active')).toBeVisible();
  });
}

test('переход к полю открытого экрана сохраняет ввод, неизвестный якорь возвращает фокус к заголовку', async ({ page }) => {
  await open(page, 'groups');
  await page.fill('#g-new', 'Техники');
  const go = section => page.evaluate(async section => {
    (await import('/static/js/modules/settings.js')).settingsGo('groups', { section, focus: true });
  }, section);
  await go('g-new');
  await expect(page.locator('#g-new')).toBeFocused();
  await expect(page.locator('#g-new')).toHaveValue('Техники');
  await go('unknown');
  await expect(page.locator('#st-body h2')).toBeFocused();
});

for (const failure of [false, true]) {
  test('задержанный экран не меняет следующую панель, ошибка ' + failure, async ({ page }) => {
    await open(page, 'groups');
    await expect(page.locator('#b-cycle')).toBeVisible();
    await page.evaluate(async () => {
      const { registerModule } = await import('/static/js/registry.js');
      const { settingsRenderScreen } = await import('/static/js/modules/settings.js');
      window.gate = Promise.withResolvers();
      registerModule({ screens: { groups: { render: async host => {
        await window.gate.promise;
        host.textContent = 'Устаревший результат';
      } } } });
      window.delayed = settingsRenderScreen({ focus: true });
    });
    await click(page, '[data-st=docs]');
    await expect(page.locator('#d-company')).toBeVisible();
    await page.evaluate(async failure => {
      if (failure) window.gate.reject(new Error('Ошибка старой панели'));
      else window.gate.resolve();
      await window.delayed;
    }, failure);
    await expect(page.locator('#d-company')).toBeVisible();
    await expect(page.locator('#st-retry')).toHaveCount(0);
  });
}

test('при ошибке стороннего экрана без объекта Error отображается текст и доступен повтор', async ({ page }) => {
  await open(page, 'groups');
  await expect(page.locator('#b-cycle')).toBeVisible();
  await page.evaluate(async () => {
    const { registerModule } = await import('/static/js/registry.js');
    registerModule({ screens: { groups: { render: () => Promise.reject('Раздел временно недоступен') } } });
  });
  await reload(page);
  await expect(page.locator('#st-body')).toContainText('Раздел временно недоступен');
  await expect(page.locator('#st-retry')).toBeVisible();
});

test('поздний список смен не перезаписывает активную панель', async ({ page }) => {
  const gate = Promise.withResolvers();
  const url = '**/api/shift-types?include_archived=true';
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: [{ id: 1234, name: 'Устаревшая смена' }] }); });
  const [request] = await Promise.all([page.waitForRequest(url), open(page, 'shifts')]);
  try {
    await click(page, '[data-st=docs]');
    await expect(page.locator('#d-company')).toBeVisible();
  } finally { gate.resolve(); }
  await (await request.response()).finished();
  await expect(page.locator('#d-company')).toBeVisible();
  expect(await page.evaluate(() => window.state.shiftTypes.some(s => s.id === 1234))).toBe(false);
});

test('обновление счётчиков после ухода из настроек не применяется', async ({ page }) => {
  const gate = Promise.withResolvers();
  await page.route(health, async r => {
    await gate.promise;
    await r.fulfill({ json: { stats: { rules_upcoming: 331 } } });
  });
  const [request] = await Promise.all([page.waitForRequest(health), open(page, 'groups')]);
  try {
    await page.evaluate(() => window.navigate('today'));
    await expect(page.locator('#view-today.active')).toBeVisible();
  } finally { gate.resolve(); }
  await (await request.response()).finished();
  const refreshed = await page.evaluate(async () => {
    const { settingsUI } = await import('/static/js/modules/settings.js');
    await new Promise(resolve => requestAnimationFrame(resolve));
    return settingsUI.health?.stats?.rules_upcoming;
  });
  expect(refreshed).not.toBe(331);
});

for (const [screen, field, button] of [['docs', '#d-company', '#d-save'], ['groups', '#b-cycle', '#b-save']]) {
  test('без права редактирования нет кнопки сохранения ' + screen, async ({ page }) => {
    await page.evaluate(async () => {
      const { applyMe } = await import('/static/js/app.js');
      const { api } = await import('/static/js/core.js');
      const me = await api('/api/auth/me');
      applyMe({ ...me, permissions: me.permissions.filter(p => p !== 'settings.edit') });
    });
    await page.route('**/api/docs/kinds', response({ pdf_available: true, kinds: [] }));
    await open(page, screen);
    await expect(page.locator(field)).toBeDisabled();
    await expect(page.locator(button)).toHaveCount(0);
    await expect(page.locator('#st-body')).not.toContainText('PDF на сервере недоступен');
  });
}
