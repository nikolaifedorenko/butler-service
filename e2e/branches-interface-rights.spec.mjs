import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const engine = '**/api/engine-settings';
const rules = '**/api/tasks/rules';
const access = '**/api/access';
const taskTab = '#ac-tabs [data-t=task-rules]';
const retry = '#task-rules-retry';
const removeRight = (page, code) => page.evaluate(code => { window.state.perms = window.state.perms.filter(p => p !== code); }, code);

test.beforeEach(async ({ page }) => prepare(page));

test('настройки расчёта по умолчанию поддерживают период и правило на группу', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  data.latest_id = null;
  data.active.valid_from = null;
  Object.assign(data.active.payload, { windows: null, groups: { Смена: {} }, period_granularity: 'half_month' });
  await page.route(engine, r => r.request().method() === 'GET' ? r.fulfill({ json: data }) : fail(r, 'Отказ сохранения'));
  await page.route(engine + '/modifiers?*', r => r.fulfill({ json: [
    { id: 35, employee_id: 987654321, name: 'external', value: 'auto', date: null },
    { id: 36, group: 'Смена', name: 'plan_equals_fact', value: '0', date: null },
  ] }));
  await page.goto('/#/settings/expert');
  const host = page.locator('#st-expert');
  for (const text of ['полмесяца', 'по умолчанию', '#987654321', 'external', 'Авто', 'группа «Смена»', 'весь период']) {
    await expect(host).toContainText(text);
  }
  await page.locator('#md-scope').selectOption('g:Смена');
  await page.route(engine + '/modifiers', r => fail(r, 'Ошибка правила'));
  const [req] = await Promise.all([page.waitForRequest(engine + '/modifiers'), click(page, '#md-add')]);
  expect(req.postDataJSON()).toMatchObject({ employee_id: null, group: 'Смена', date: null, period_start: expect.stringMatching(/-01$/) });
  await toast(page, 'Ошибка правила');
  await host.locator('details summary').first().click();
  await expect(host).toContainText('1-е или 16-е число');
  const [save] = await Promise.all([page.waitForRequest(engine), click(page, '#es-save')]);
  expect(save.postDataJSON().base_version_id).toBeNull();
  await toast(page, 'Отказ сохранения');
});

test('справочники открываются без групп и не предлагают запись без права правки', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  data.active.payload.groups = [{ name: 'Техники' }];
  await page.route(engine, r => r.fulfill({ json: data }));
  await page.route(engine + '/modifiers?*', r => r.fulfill({ json: [{ id: 99, name: 'plan_equals_fact', value: '0' }] }));
  await page.goto('/#/settings/expert');
  await expect(page.locator('#md-scope option[value="g:Техники"]')).toHaveText('группа «Техники»');
  await removeRight(page, 'settings.edit');
  data.active.payload.groups = null;
  await page.evaluate(async () => {
    const { renderEngineSettings } = await import('/static/js/modules/engine_settings.js');
    await renderEngineSettings(document.querySelector('#st-expert'));
  });
  await expect(page.locator('#es-json')).toHaveJSProperty('readOnly', true);
  await expect(page.locator('#md-add,#es-save,[data-mod-del]')).toHaveCount(0);
});

test('после отказа повторного чтения правил клавиатурный фокус остаётся на повторе', async ({ page }) => {
  await page.route(rules, r => fail(r, 'Отказ'));
  await open(page, 'access');
  await click(page, taskTab);
  await click(page, retry);
  await expect(page.locator(retry)).toBeFocused();
  await removeRight(page, 'tasks.rules');
  await click(page, retry);
  await expect(page.locator('#rl-add')).toBeVisible();
  await expect(page.locator(taskTab)).toHaveCount(0);
});

test('занятую роль нельзя удалить без предупреждения, базовый запрет виден в правах', async ({ page }) => {
  const data = await (await page.request.get('/api/access')).json();
  data.roles.push({ ...data.roles[0], role: 'test_role', title: 'Подмена', builtin: false, defaults: [], users: 1 });
  data.groups = [{ id: 714, name: 'Резерв', members: [90210], grants: {}, description: '' }];
  data.users[0].groups = [90211];
  await page.route(access, r => r.fulfill({ json: data }));
  await open(page, 'access');
  await click(page, '[data-role-del=test_role]');
  await expect(page.locator('#modal')).toContainText('Роль назначена пользователям (1)');
  await click(page, '#modal [data-no]');
  await click(page, '[data-role=test_role]');
  await expect(page.locator('#modal')).toContainText('запрещено');
  await page.keyboard.press('Escape');
  await click(page, '#ac-tabs [data-t=groups]');
  await expect(page.locator('#ac-body')).toContainText('90210');
  await click(page, '#ac-tabs [data-t=users]');
  await expect(page.locator('#ac-body')).toContainText('90211');
});

test('ошибка чтения аудита сохраняет фильтры и допускает повтор', async ({ page }) => {
  await page.route('**/api/audit?*', r => fail(r, 'Журнал недоступен'));
  await open(page, 'audit');
  await expect(page.locator('#au-body')).toContainText('Журнал недоступен');
  await expect(page.locator('#af-action option')).toHaveCount(1);
});

for (const screen of ['access', 'rules', 'save', 'audit']) {
  for (const error of screen === 'audit' ? [true] : [true, false]) {
    test('после перехода устаревший ответ не открывает ' + screen + (error ? ' при отказе' : ' при успехе'), async ({ page }) => {
      const url = screen === 'access' ? access : screen === 'audit' ? '**/api/audit?*' : rules;
      const gate = Promise.withResolvers();
      const change = screen === 'save';
      if (screen === 'rules' || change) await open(page, 'access');
      if (change) {
        await click(page, taskTab);
        await expect(page.locator('#task-rules-title')).toBeVisible();
        await page.getByRole('button', { name: 'Сохранить правила' }).evaluate(button => button.click());
        await page.locator('#ac-body input[type=checkbox]').first().click();
      }
      await page.route(url, async r => {
        await gate.promise;
        if (error) return fail(r, 'Устаревший отказ');
        return r.fulfill({ json: screen === 'access' ? {} : { roles: [], rules: [] } });
      });
      const action = () => change ? page.getByRole('button', { name: 'Сохранить правила' }).click()
        : screen === 'rules' ? click(page, taskTab) : open(page, screen);
      const [req] = await Promise.all([page.waitForRequest(url), action()]);
      try {
        await open(page, 'today');
        await expect(page.locator('#view-today.active')).toBeVisible();
      } finally { gate.resolve(); }
      await (await req.response()).finished();
      await expect(page.locator('#view-today.active')).toBeVisible();
      await expect(page.locator('#toast-host')).not.toContainText('Правила задач сохранены');
    });
  }
}

test('загрузка правил без открытой панели не обращается к серверу', async ({ page }) => {
  const reads = [];
  page.on('request', r => { if (r.url().includes('/api/engine-settings')) reads.push(r.url()); });
  await page.evaluate(async () => {
    const { renderEngineSettings } = await import('/static/js/modules/engine_settings.js');
    await renderEngineSettings(document.querySelector('#st-expert'));
  });
  expect(reads).toEqual([]);
});

test('старые адреса доступа и аудита не открывают скрытый раздел настроек', async ({ page }) => {
  await page.evaluate(async () => (await import('/static/js/app.js')).applyMe({ menu: [], permissions: [] }));
  await open(page, 'access');
  await open(page, 'audit');
  await expect(page.locator('#view-today.active')).toBeVisible();
  await expect(page.locator('#view-settings')).toBeHidden();
});
