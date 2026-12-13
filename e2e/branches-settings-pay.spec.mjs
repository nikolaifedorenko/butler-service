import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const settings = '**/api/settings';
const response = json => r => r.fulfill({ json });

const modifiers = engine + '/modifiers?*';
const rules = engine + '/rules/resolve?*';
const employees = '**/api/employees';
const directory = page => page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
const rule = { id: 9, date: '2026-12-05', employee_id: 71, name: 'double_overtime', value: '1' };

test('неизвестные настройки не позволяют править глобальное правило или добавлять группу', async ({ page }) => {
  await page.route(engine, response({ active: null }));
  await page.route(modifiers, response([]));
  await open(page, 'pay');
  await expect(page.locator('[data-gd=plan_equals_fact]')).toBeDisabled();
  await expect(page.locator('[data-gd=double_overtime]')).toBeDisabled();
  await click(page, '[data-st=groups]');
  await expect(page.locator('#g-add')).toBeDisabled();
  await expect(page.locator('#b-save')).toBeEnabled();
});

test('карточки без глобальных значений используют черновик, список сотрудников и групп — доступные данные', async ({ page }) => {
  await page.route(engine, response({ active: { payload: {} } }));
  await page.route(modifiers, response([rule]));
  await page.route(employees, response([
    { id: 71, full_name: 'Иванов', group: 'Техники' }, { id: 72, full_name: '' }, { id: 73, full_name: '' },
  ]));
  await directory(page);
  await open(page, 'pay');
  await expect(page.locator('#st-body')).toContainText('Иванов');
  await page.selectOption('[data-gd=plan_equals_fact]', 'yes');
  await expect(page.locator('[data-draft-publish]')).toBeEnabled();
  await click(page, '#py-add');
  await expect(page.locator('#wz-scope')).toContainText('Иванов · Техники');
  await page.selectOption('#wz-scope', 'e:72');
  await expect(page.locator('#wz-preview')).toContainText('e:72');
  await page.keyboard.press('Escape');
  await page.route(rules, r => fail(r, 'Ошибка проверки'));
  await click(page, '#py-resolve');
  await expect(page.locator('#rs-emp')).toContainText('Иванов · Техники');
  await expect(page.locator('#rs-out')).toContainText('Ошибка проверки');
});

test('проверитель оплаты различает включённое, выключенное и автоматическое правила', async ({ page }) => {
  const employee = { id: 71, full_name: 'Иванов', group: 'Смена 1' };
  const defaults = { source: { kind: 'global_default', text: 'Общее правило из справочников' }, chain: [] };
  await page.route(employees, response([employee]));
  await directory(page);
  await page.route(rules, response({
    employee, date: '2026-12-05', code: '', plan_minutes: 0,
    period: { start: '2026-12-01', end: '2026-12-31', granularity: 'month' },
    modifiers: [
      { ...defaults, name: 'double_overtime', title: 'Двойные переработки', value: '1', text: 'Да' },
      { ...defaults, name: 'pays_overtime', title: 'Оплачиваются ли переработки', value: '0', text: 'Нет' },
      { ...defaults, name: 'plan_equals_fact', title: 'План=Факт', value: 'auto', text: 'Авто (по коду Табеля)' },
      { name: 'counts_in_ut', title: 'Учитываются ли часы в УТ', value: null, text: '—', chain: [],
        source: { kind: 'none', text: 'В Табеле нет строки за этот день — значение не разрешается' } },
    ],
  }));
  await open(page, 'pay');
  await click(page, '#py-resolve');
  const badge = title => page.locator('#rs-out .rule-card')
    .filter({ has: page.getByRole('heading', { name: title, exact: true }) }).locator('.rc-head > .badge');
  await expect(badge('Двойные переработки')).toHaveText('Да');
  await expect(badge('Двойные переработки')).toHaveClass('badge ok');
  await expect(badge('Оплачиваются ли переработки')).toHaveText('Нет');
  await expect(badge('Оплачиваются ли переработки')).toHaveClass('badge muted');
  await expect(badge('План=Факт')).toHaveText('Авто (по коду Табеля)');
  await expect(badge('План=Факт')).toHaveClass('badge info');
  await expect(badge('Учитываются ли часы в УТ')).toHaveText('—');
  await expect(badge('Учитываются ли часы в УТ')).toHaveClass('badge info');
});

test('когда список сотрудников пуст, проверитель не запускает запрос', async ({ page }) => {
  const requests = [];
  await page.route(rules, r => { requests.push(r.request().url()); return fail(r, 'Пустой запрос'); });
  await page.route(employees, r => r.fulfill({ status: 204 }));
  await page.route(modifiers, response([rule]));
  await directory(page);
  await open(page, 'pay');
  await expect(page.locator('#st-body')).toContainText('сотрудник #71');
  await click(page, '#py-add');
  await expect(page.locator('#wz-scope [value^="e:"]')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await click(page, '#py-resolve');
  await expect(page.locator('#rs-out')).toContainText('Выберите сотрудника');
  await click(page, '#rs-go');
  expect(requests).toEqual([]);
  await page.keyboard.press('Escape');
  await click(page, '[data-st=groups]');
  await expect(page.locator('#b-cycle')).toBeVisible();
});

test('ошибка чтения ответа проверителя без текста не оставляет индикатор загрузки', async ({ page }) => {
  await open(page, 'pay');
  await expect(page.locator('#py-resolve')).toBeVisible();
  await page.evaluate(() => {
    const fetch = window.fetch;
    window.fetch = async (...args) => {
      const response = await fetch(...args);
      if (response.url.includes('/rules/resolve?')) response.text = async () => { throw new Error(); };
      return response;
    };
  });
  await click(page, '#py-resolve');
  await expect(page.locator('#rs-out')).toContainText('Error');
});

test('только чтение показывает переопределение без кнопки удаления', async ({ page }) => {
  await page.route(modifiers, response([rule]));
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'settings.edit'); });
  await open(page, 'pay');
  await expect(page.locator('#st-body')).toContainText('сотрудник #71');
  await expect(page.locator('[data-del="9"]')).toHaveCount(0);
});

test('пустая версия без групп принимает первый элемент, сохранение цикла передаёт пустой список настроек', async ({ page }) => {
  await page.route(settings, response({ base: { cycle: '2/2' } }));
  await page.route(engine, response({ active: { payload: {} } }));
  await open(page, 'groups');
  await page.fill('#g-new', 'Первая группа');
  await click(page, '#g-add');
  await expect(page.locator('[data-gdel="Первая группа"]')).toBeVisible();
  const [request] = await Promise.all([page.waitForRequest(settings + '/base'), click(page, '#b-save')]);
  expect(request.postDataJSON().groups).toEqual({});
});

test('неполный поисковый индекс содержит коды, записи без подписи и не зависит от списка смен', async ({ page }) => {
  await page.route(settings, response({ items: [{ key: 'demo_flag' }] }));
  await page.route(engine, response({ active: { payload: { day_code_policy: { ОТ: {} } } } }));
  await page.route('**/api/shift-types', r => r.fulfill({ status: 204 }));
  await directory(page);
  await open(page, 'groups');
  await expect(page.locator('#g-new')).toBeVisible();
  await click(page, '#st-search');
  await page.fill('#sp-q', 'Код Табеля «ОТ»');
  await expect(page.locator('#sp-res b')).toContainText('Код Табеля «ОТ»');
  await page.fill('#sp-q', 'demo_flag');
  await expect(page.locator('#sp-res b')).toContainText('demo_flag');
  await page.fill('#sp-q', 'Часовой пояс');
  await expect(page.locator('#sp-res')).toContainText('Часовой пояс');
});

test('обновление конфигурации при смене раздела не отправляет текст предыдущего шаблона', async ({ page }) => {
  const config = '**/api/notify/config';
  const templates = '**/api/notify/templates';
  const gate = Promise.withResolvers();
  await page.route(config, response({ config: { telegram: { token_set: true, token_masked: '•••' } } }));
  await page.route(templates + '/tasks', response({}));
  await page.route(templates, response({ templates: [
    { domain: 'night', text: 'Текст ночи', title: 'Ночная служба' },
    { domain: 'tasks', text: 'Текст задачи', title: 'Поручения' },
  ] }));
  await open(page, 'notify');
  await expect(page.locator('#np-text')).toHaveValue('Текст ночи');
  await expect(page.locator('#st-body')).toContainText('токен сохранён');
  await page.route(config, async r => { await gate.promise; return r.fulfill({ json: { config: {} } }); });
  try {
    await page.selectOption('#np-domain', 'tasks');
    const [req] = await Promise.all([page.waitForRequest(templates + '/tasks'), page.locator('#np-save').press('Enter')]);
    expect(req.postDataJSON().text).toBe('Текст задачи');
  } finally { gate.resolve(); }
  await toast(page, 'Шаблон сохранён');
});
