import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const settings = '**/api/settings';
const response = json => r => r.fulfill({ json });

test('до чтения профиля настройки не публикуют список экранов', async ({ page }) => {
  const gate = Promise.withResolvers();
  const url = '**/api/auth/me';
  await page.route(url, async route => { await gate.promise; return route.continue(); });
  try {
    await Promise.all([page.waitForRequest(url), page.reload({ waitUntil: 'commit' })]);
    const items = await page.evaluate(async () => (await import('/static/js/modules/settings.js')).settingsScreens());
    expect(items).toEqual([]);
  } finally { gate.resolve(); }
  await expect(page.locator('#view-today.active')).toBeVisible();
});

test('после отзыва права поиск не открывает экран из прежней выдачи', async ({ page }) => {
  await open(page, 'groups');
  await click(page, '#st-search');
  await page.fill('#sp-q', 'часовой пояс');
  await expect(page.locator('#sp-res')).toContainText('Часовой пояс');
  await page.evaluate(async () => (await import('/static/js/app.js')).applyMe({}));
  await page.fill('#sp-q', 'часовой');
  await page.locator('#sp-q').press('Enter');
  await expect(page.locator('#cl-tz')).toHaveCount(0);
});

test('необязательное название смены не препятствует отмене архивирования', async ({ page }) => {
  await page.route('**/api/shift-types?include_archived=true', response([
    { id: 421, code: 'ДЕНЬ', kind: 'work', name: '', start_time: '08:00', end_time: '18:00', planned_hours: 10 },
  ]));
  await open(page, 'shifts');
  await click(page, '[data-archive="421"]');
  await expect(page.locator('#modal')).toContainText('Архивировать смену');
  await expect(page.locator('#modal')).not.toContainText('undefined');
  await page.keyboard.press('Escape');
  await expect(page.locator('[data-archive="421"]')).toBeVisible();
});

test('выбор шаблона с одинаковым текстом снимает несохранённую правку прошлого раздела', async ({ page }) => {
  await page.route('**/api/notify/config', response({ config: {} }));
  await page.route('**/api/notify/templates', response({ templates: [
    { domain: 'night', text: 'Исходный', title: 'Ночная служба' },
    { domain: 'tasks', text: 'Исходный', title: 'Поручения' },
    { domain: 'cars', title: 'Кары' },
  ] }));
  await open(page, 'notify');
  await page.fill('#np-text', 'Правка ночи');
  await page.selectOption('#np-domain', 'tasks');
  await expect(page.locator('#np-text')).toHaveValue('Исходный');
  await page.selectOption('#np-domain', 'cars');
  await expect(page.locator('#np-text')).toHaveValue('');
});

test('отложенный предпросмотр не появляется на главной странице', async ({ page }) => {
  const gate = Promise.withResolvers();
  const templates = '**/api/notify/templates';
  const url = templates + '/night/preview';
  await page.route('**/api/notify/config', response({ config: {} }));
  await page.route(templates, response({ templates: [{ domain: 'night', text: 'Ночь' }] }));
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: { text: 'Ночь' } }); });
  await open(page, 'notify');
  const [request] = await Promise.all([page.waitForRequest(url), click(page, '#np-preview')]);
  try { await page.evaluate(() => window.navigate('today')); } finally { gate.resolve(); }
  await (await request.response()).finished();
  await expect(page.locator('#view-today.active')).toBeVisible();
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('кнопки клавиатуры вне навигации не выбирают пункт, отсутствие данных оболочки не блокирует поиск', async ({ page }) => {
  await page.route(settings, r => fail(r, 'Нет настроек'));
  await page.route(health, response({ checks: [] }));
  await page.route(engine, response({ active: { payload: {} } }));
  await open(page, 'groups');
  await expect(page.locator('#b-cycle')).toBeDisabled();
  await click(page, '#st-search');
  await page.fill('#sp-q', 'Часовой пояс');
  await page.locator('#sp-q').press('Home');
  await expect(page.locator('#sp-res')).toContainText('Часовой пояс');
});
