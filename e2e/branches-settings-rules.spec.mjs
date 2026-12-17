import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';
test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const response = json => r => r.fulfill({ json });

test('выбор сотрудника или группы на один день меняет уровень правила', async ({ page }) => {
  await open(page, 'overview');
  await click(page, '#ov-wizard');
  await page.selectOption('#wz-when', 'day');
  for (const [prefix, level] of [['e:', 1], ['g:', 3]]) {
    const val = await page.locator('#wz-scope option[value^="' + prefix + '"]').first().getAttribute('value');
    await page.selectOption('#wz-scope', val);
    await expect(page.locator('#wz-preview .level-badge')).toHaveText(String(level));
  }
});

test('проверка правила для полумесяца по умолчанию и пустая дата', async ({ page }) => {
  const date = '2027-01-01';
  let requests = 0;
  await page.route(engine + '/rules/resolve?*', r => {
    requests++;
    return response({ employee: { full_name: 'Серов', group: 'Смена 1' }, date, code: 'В', plan_minutes: 0,
      period: { start: date, end: '2027-01-15', granularity: 'half_month' }, modifiers: [] })(r);
  });
  await open(page, 'overview');
  await click(page, '#ov-resolve');
  await expect(page.locator('#rs-out')).toContainText('полмесяца');
  await expect(page.locator('#rs-out')).toContainText('По умолчанию');
  await page.fill('#rs-date', '');
  await click(page, '#rs-go');
  expect(requests).toBe(1);
});

test('правило группы и сотрудника в календаре совпадает с подписью в настройках', async ({ page }) => {
  await page.route('**/api/doublepay?year=*', response({ days: [{ month: 1, day: 4, scope: 'Все', note: 'Праздник' }],
    vip: [{ start_date: '2027-01-04', end_date: '2027-01-04', employee_full_name: 'Серов Илья' }] }));
  const date = '2027-01-04';
  const employee = await page.evaluate(() => window.state.employees[0]);
  await page.route(engine + '/modifiers?*', response([
    { date, title: 'По группе', group: 'Смена 1', name: 'plan_equals_fact', value: '' },
    { date, title: 'По сотруднику', employee_id: employee.id, name: 'plan_equals_fact', value: '2' },
    { title: 'Без ограничения', name: 'plan_equals_fact', value: 'no' },
  ]));
  await page.route(engine, response({ versions: [{ valid_from: date }, { valid_from: null }] }));
  await page.evaluate(async () => {
    const { settingsUI } = await import('/static/js/modules/settings.js');
    Object.assign(settingsUI, { calYear: 2027, calMonth: 1 });
    window.state.perms = window.state.perms.filter(x => x !== 'settings.edit');
  });
  await open(page, 'calendar');
  await click(page, '[data-day="2027-01-04"]');
  const panel = page.locator('#cl-day');
  for (const text of ['Смена 1', employee.short_name || employee.full_name, 'Праздник', 'Серов Илья']) await expect(panel).toContainText(text);
  await expect(page.locator('[data-day-rule]')).toHaveCount(0);
});

test('обзор ограничивает длинный список ошибок и разрешает искать пустую версию', async ({ page }) => {
  const checks = Array.from({ length: 14 }, (_, i) => ({ text: 'Проверка ' + i, level: 'error', screen: 'groups' }));
  await page.route(health, response({ checks }));
  await page.route(engine, response({ active: null }));
  await open(page, 'overview');
  await expect(page.locator('#st-body')).toContainText('и ещё 2');
  await click(page, '#ov-window');
  await expect(page.locator('#modal')).toBeHidden();
  await click(page, '#ov-code');
  await expect(page.locator('#modal')).toBeHidden();
  await click(page, '#st-search');
  await page.fill('#sp-q', 'zzz-missing');
  await page.locator('#sp-q').press('Enter');
  await expect(page.locator('#sp-q')).toBeVisible();
});

test('сравнение версии без комментария и уход во время отказа восстановления', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  await page.route(engine, response({ ...data, versions: [{ id: 971, valid_from: '2025-01-01', created_at: null }] }));
  await page.route(health, response({ recent: [{}] }));
  const request = engine + '?version_id=971';
  await page.route(request, response(data));
  await open(page, 'system');
  await click(page, '[data-show="971"]');
  await expect(page.locator('#modal')).toContainText('01.01.2025');
  await page.keyboard.press('Escape');
  const gate = Promise.withResolvers();
  await page.route(request, async r => { await gate.promise; await fail(r, 'Ошибка старой версии'); });
  const done = page.waitForResponse(request);
  try {
    await Promise.all([page.waitForRequest(request), click(page, '[data-rollback="971"]')]);
    await open(page, 'overview');
    await expect(page.locator('#ov-versions')).toBeVisible();
  } finally { gate.resolve(); }
  await (await done).finished();
  await expect(page.locator('#toast-host')).not.toContainText('Ошибка старой версии');
});

for (const [button, field] of [['#nt-save', '#nt-token'], ['#ne-save', '#ne-pass']]) {
  test('после отправки сохраняется повторный ввод ' + field, async ({ page }) => {
    const gate = Promise.withResolvers();
    const url = '**/api/notify/config';
    let saved = false;
    await page.route(url, async r => {
      if (r.request().method() === 'GET') {
        const mask = saved ? '•••' : '';
        return response({ config: { ready: { email: true }, telegram: { token_masked: mask }, email: { password_masked: mask } } })(r);
      }
      await gate.promise;
      saved = true;
      await response({ changed: [] })(r);
    });
    await page.route('**/api/notify/templates', response({ templates: [] }));
    await open(page, 'notify');
    await page.fill(field, 'первый ввод');
    await page.fill(button.replace('-save', '-code'), '012345');
    try {
      await Promise.all([page.waitForRequest(url), click(page, button)]);
      await page.fill(field, 'новый ввод');
    } finally { gate.resolve(); }
    await toast(page, 'сохранены');
    await expect(page.locator(field)).toHaveAttribute('placeholder', '•••');
    await expect(page.locator(field)).toHaveValue('новый ввод');
  });
}

test('лимит опоздания, границы категорий и правка версии без комментария', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  delete data.latest_id;
  await page.route(engine, r => r.request().method() === 'GET' ? response(data)(r) : fail(r, 'Отказ версии'));
  await page.route(health, response({ periods: { last_closed: { start: '2025-01-01', complete: true } } }));
  await open(page, 'calc');
  for (const [id, val] of [['#cl-late', ''], ['#cl-cat-start', '00:00'], ['#cl-cat-end', '01:00']]) {
    await page.fill(id, val);
    await page.locator(id).dispatchEvent('change');
  }
  const weight = page.locator('[data-weight]').first();
  await weight.fill('');
  await weight.dispatchEvent('change');
  await expect(weight).toHaveValue('1');
  await click(page, '[data-draft-publish]');
  await click(page, '#modal [data-save]');
  await toast(page, 'Напишите комментарий');
  await page.fill('#pb-note', 'Новая версия');
  await page.fill('#pb-from', '');
  await page.locator('#pb-from').dispatchEvent('change');
  await click(page, '#modal [data-save]');
  await toast(page, 'Укажите дату');
  await page.fill('#pb-from', '2027-02-01');
  await click(page, '#modal [data-save]');
  await toast(page, 'Отказ версии');
});
