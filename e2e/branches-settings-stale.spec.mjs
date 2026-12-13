import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const settings = '**/api/settings';
const response = json => r => r.fulfill({ json });

test('ответ предыдущего экрана не заменяет основу уже изменённого черновика', async ({ page }) => {
  const gate = Promise.withResolvers();
  const latest = await (await page.request.get('/api/engine-settings')).json();
  await page.route(engine, response(latest));
  await page.route(engine, async r => {
    await gate.promise;
    await r.fulfill({ json: { active: null } });
  }, { times: 1 });
  const [first] = await Promise.all([page.waitForRequest(engine), open(page, 'calc')]);
  try {
    await page.locator('[data-st=groups]').press('Enter');
    await page.fill('#g-new', 'Дежурная группа');
    await page.locator('#g-add').press('Enter');
    await expect(page.locator('[data-draft-publish]')).toBeEnabled();
  } finally { gate.resolve(); }
  await (await first.response()).finished();
  await click(page, '[data-draft-publish]');
  await expect(page.locator('#pb-preview')).toBeVisible();
  await expect(page.locator('#modal')).toContainText('Дежурная группа');
});

test('переход к скрытому модулю ограничен правом манифеста и прежний экран остаётся активным', async ({ page }) => {
  await open(page, 'groups');
  await expect(page.locator('#g-new')).toBeVisible();
  await page.evaluate(async () => {
    const { settingsGo } = await import('/static/js/modules/settings.js');
    window.state.perms = [];
    settingsGo('calc');
  });
  await expect(page.locator('#g-new')).toBeVisible();
  await expect(page.locator('#cl-late')).toHaveCount(0);
});

test('неуказанный список кодов допускает просмотр исторического окна без подстановки другого кода', async ({ page }) => {
  await page.route(engine, response({ active: { payload: {
    windows: { 'А 8': { start_minute: 0, end_minute: 480 } },
  } } }));
  await open(page, 'codes');
  await click(page, '[data-tab=windows]');
  await click(page, '[data-win="А 8"]');
  await expect(page.locator('#nw-code')).toHaveValue('А');
  await click(page, '#modal [data-save]');
  await toast(page, 'Такого кода нет');
});

test('обновление панели без старых проверок не сохраняет ошибочный индикатор', async ({ page }) => {
  await page.route(health, response({ checks: [{ level: 'error', title: 'Проверьте расчёт' }] }));
  await open(page, 'groups');
  await expect(page.locator('[data-st=overview] .cnt.bad')).toHaveText('1');
  await page.evaluate(async () => {
    const { settingsRenderNav } = await import('/static/js/modules/settings.js');
    settingsRenderNav(null, 0);
  });
  await expect(page.locator('[data-st=overview] .cnt.bad')).toHaveCount(0);
});

test('самостоятельный календарь без выбранного периода показывает текущий месяц и версию без комментария', async ({ page }) => {
  const month = await page.evaluate(() => String(window.state.year) + '-' + String(window.state.month).padStart(2, '0'));
  await page.route(engine, response({ active: null }));
  await page.route(engine + '/modifiers?*', response([]));
  await page.route('**/api/doublepay?year=*', response({ days: [], vip: [] }));
  const first = await page.evaluate(async () => {
    const { MODULE_SCREENS } = await import('/static/js/registry.js');
    const host = document.querySelector('#view-settings');
    await MODULE_SCREENS.calendar.render(host);
    return host.querySelector('.cal').textContent;
  });
  expect(first).toContain('1');
  await expect(page.locator('#cl-label')).toContainText(month.slice(0, 4));
});

test('пустой справочник видов при открытии вкладки кодов не мешает создать окно с полуночи', async ({ page }) => {
  await page.route('**/api/docs/kinds', response({ placeholders: {} }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await page.route(engine, response({ active: { payload: { day_code_policy: { Я: { carries_hours: true } } } } }));
  await open(page, 'codes');
  await click(page, '[data-tab=windows]');
  await click(page, '#cd-add');
  await page.fill('#nw-start', '00:00');
  await page.fill('#nw-end', '12:00');
  await click(page, '#modal [data-save]');
  await expect(page.locator('[data-win="Я 12"]').locator('..').locator('..')).toContainText('00:00–12:00');
});

test('запоздалый успешный ответ диагностики не перекрывает другой экран', async ({ page }) => {
  await open(page, 'system');
  await expect(page.locator('#sy-selfcheck')).toBeVisible();
  const url = '**/api/selfcheck';
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { ok: true } }); });
  const [request] = await Promise.all([page.waitForRequest(url), click(page, '#sy-selfcheck')]);
  try {
    await click(page, '[data-st=docs]');
    await expect(page.locator('#d-company')).toBeVisible();
  } finally { gate.resolve(); }
  await (await request.response()).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(resolve)));
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('чтение расчёта и смен не даёт менять порядок или архивировать смены', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'settings.edit'); });
  await open(page, 'calc');
  await expect(page.locator('#cl-late')).toBeDisabled();
  await expect(page.locator('[data-order=cascade] .item').first()).toBeVisible();
  await expect(page.locator('[data-move]')).toHaveCount(0);
  await click(page, '[data-st=shifts]');
  await expect(page.locator('#st-body .shift-pill').first()).toBeVisible();
  await expect(page.locator('[data-archive], #sh-add, #sh-new')).toHaveCount(0);
});

test('смена правила в мастере обновляет значения, назначение на день не отправляет начало периода', async ({ page }) => {
  await page.route(health, response({ stats: { rules_active: 4 } }));
  await page.route(engine + '/rules/resolve?*', response({
    employee: { full_name: 'Орлов', group: 'Дежурные' }, date: '2026-12-05',
    period: { start: '2026-12-01', end: '2026-12-31', granularity: 'month' },
    modifiers: [{ title: 'Двойной тариф', text: 'Да', value: '1', source: { text: 'Приказ' }, scope: 'Дежурные', chain: [] }],
  }));
  await open(page, 'pay');
  await expect(page.locator('[data-st=pay] .cnt')).toHaveText('4');
  await click(page, '#py-resolve');
  await expect(page.locator('#rs-out')).toContainText('область: Дежурные');
  await page.keyboard.press('Escape');
  await click(page, '#py-add');
  await page.selectOption('#wz-name', 'plan_equals_fact');
  await page.selectOption('#wz-value', 'auto');
  await page.selectOption('#wz-when', 'day');
  await page.fill('#wz-date', '2026-12-05');
  const [request] = await Promise.all([page.waitForRequest(engine + '/modifiers'), click(page, '#modal [data-save]')]);
  expect(request.postDataJSON()).toMatchObject({ name: 'plan_equals_fact', value: 'auto', date: '2026-12-05', period_start: null });
});

test('публикация для открытого периода не требует пересчёта закрытого месяца', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  await page.route(engine, r => r.fulfill({ json: r.request().method() === 'GET'
    ? data : { applies_from: '2027-01-01', period: { closed: false } } }));
  await open(page, 'groups');
  await page.fill('#g-new', 'Дежурные января');
  await click(page, '#g-add');
  await click(page, '[data-draft-publish]');
  await page.fill('#pb-note', 'Проверка отображения');
  await page.fill('#pb-from', '2027-01-01');
  await click(page, '#modal [data-save]');
  await toast(page, 'Настройки опубликованы');
  await expect(page.locator('#toast-host')).not.toContainText('период закрыт');
});
