import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';
test.beforeEach(prepareAdmin);
const settings = '**/api/settings';
const health = '**/api/engine-settings/health';
const engine = '**/api/engine-settings';
const response = json => r => r.fulfill({ json });

for (const [screen, selector] of [['docs', '#d-save'], ['groups', '#b-save']]) {
  test('без исходных данных не сохраняются пустые поля ' + screen, async ({ page }) => {
    await page.route(settings, r => fail(r, 'Ошибка чтения'));
    await page.route(health, r => fail(r, 'Ошибка контроля'));
    await open(page, screen);
    await expect(page.locator(selector)).toBeDisabled();
    await expect(page.locator('#st-body')).toContainText('Настройки не загрузились');
  });
}

test('информация о системе при недоступном счётчике и без истории', async ({ page }) => {
  await page.route(settings, r => fail(r, 'Ошибка чтения'));
  await page.route(health, r => fail(r, 'Ошибка контроля'));
  await page.route(engine, response({ active: null }));
  await open(page, 'system');
  await expect(page.locator('#st-body')).toContainText('История пуста');
  await click(page, '#sy-versions');
  await expect(page.locator('#modal')).toContainText('Верси');
});

test('обзор с предстоящим правилом и записью аудита без названия', async ({ page }) => {
  await page.route(health, response({ checks: [], recent: [{}], upcoming: [
    { date: '2027-02-01', kind: 'rule', text: 'Правило февраля', screen: 'system' },
  ] }));
  await page.route(engine, response({ active: null }));
  await open(page, 'overview');
  await expect(page.locator('#st-body')).toContainText('Правило февраля');
  await expect(page.locator('#st-body')).toContainText('Изменение настроек');
  await click(page, '#ov-compare');
  await expect(page.locator('#toast-host')).not.toBeEmpty();
});

test('базовый цикл сохраняет только заданные свойства, проверяет пустую и повторную группу', async ({ page }) => {
  await page.route(settings, response({ base: { cycle: 'custom:РРВ', groups: { А: { off_weekdays: [6] } } } }));
  await page.route(health, response({ checks: [{ screen: 'groups', level: 'error', title: 'Проверьте группу' }] }));
  await open(page, 'groups');
  await click(page, '#g-add');
  await toast(page, 'Введите название');
  await page.fill('#g-new', 'Смена 1');
  await click(page, '#g-add');
  await toast(page, 'Такая группа уже есть');
  await expect(page.locator('#b-cycle-custom')).toHaveValue('РРВ');
  const [req] = await Promise.all([page.waitForRequest('**/api/settings/base'), click(page, '#b-save')]);
  expect(req.postDataJSON()).toMatchObject({ cycle: 'custom:РРВ', groups: { А: { off_weekdays: [6] } } });
});

test('пустые реквизиты и выключенный флаг отправляются строками', async ({ page }) => {
  await page.route('**/api/docs/kinds', response({}));
  await page.route(settings, r => r.request().method() === 'GET' ? response({ items: [
    { key: 'label', type: 'str', value: null }, { key: 'enabled', type: 'bool', value: false },
  ] })(r) : fail(r, 'Отказ записи'));
  await open(page, 'docs');
  const [req] = await Promise.all([
    page.waitForRequest(r => r.method() === 'PUT' && new URL(r.url()).pathname === '/api/settings'),
    click(page, '#dc-save'),
  ]);
  expect(req.postDataJSON()).toEqual([{ key: 'label', value: '' }, { key: 'enabled', value: '0' }]);
  await click(page, '#d-kind-help');
  await expect(page.locator('#modal')).toBeVisible();
});

test('изменение часов не затирает другое окно того же кода', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  const p = data.active.payload;
  const code = Object.keys(p.day_code_policy).find(c => p.day_code_policy[c].carries_hours);
  p.windows = { [code + ' 8']: { start_minute: 480, end_minute: 960 }, [code + ' 9']: { start_minute: 600, end_minute: 1140 } };
  await page.route(engine, response(data));
  await open(page, 'codes');
  await click(page, '[data-tab=windows]');
  await click(page, '[data-win="' + code + ' 8"]');
  const save = () => click(page, '#modal [data-save]');
  await page.fill('#nw-hours', '');
  await save();
  await toast(page, 'Заполните');
  await page.fill('#nw-hours', '9');
  await page.fill('#nw-end', '07:00');
  await save();
  await toast(page, 'Конец окна');
  await page.fill('#nw-end', '16:00');
  await save();
  await toast(page, 'уже есть');
  await page.fill('#nw-hours', '7');
  await save();
  await expect(page.locator('[data-win="' + code + ' 7"]')).toBeVisible();
  await expect(page.locator('[data-win="' + code + ' 9"]').locator('..').locator('..')).toContainText('19:00');
});

for (const section of ['calc', 'codes']) {
  test('нет действующей версии для ' + section, async ({ page }) => {
    await page.route(engine, response({ active: null }));
    await open(page, section);
    await expect(page.locator('#st-body')).toContainText('Справочники не загружены');
  });
}

test('очистка времени категории не меняет черновик', async ({ page }) => {
  await open(page, 'calc');
  const start = page.locator('#cl-cat-start');
  const categories = () => page.evaluate(async () => (await import('/static/js/modules/settings.js')).settingsDraft().categories);
  await expect(start).toBeVisible();
  const before = await categories();
  await start.fill('');
  await start.dispatchEvent('change');
  expect(await categories()).toEqual(before);
});

test('сравнение версий показывает пропавшие и добавленные поля в обоих направлениях', async ({ page }) => {
  const old = { tz: 'UTC', day_code_policy: { A: {}, B: { punch_in: false, title: 'Старый', color: '#111111' } } };
  const next = { tz: 'Europe/Moscow', weights: { A: 2 }, placement_order: ['A'], cascade_order: ['B'],
    day_code_policy: { A: { doc_type: 'leave', title: 'Начало', color: '#777777', carries_hours: true, punch_out: false }, B: {}, C: {} } };
  for (const [a, b, label] of [[old, next, 'Начало'], [next, old, 'Старый'], [{}, {}, 'изменений нет'], [null, next, 'изменений нет']]) {
    await page.evaluate(async ([from, to]) => (await import('/static/js/modules/settings.js')).settingsDiffModal(from, to), [a, b]);
    await expect(page.locator('#modal')).toContainText(label);
    await click(page, '#modal [data-ok]');
  }
});

test('подписи неполного периода ограничивают список пятью именами', async ({ page }) => {
  const labels = await page.evaluate(async () => {
    const { closedPeriodText, settingsAppliesFrom, settingsMin, settingsSnap } = await import('/static/js/modules/settings.js');
    const row = { start: '2026-11-01', closed_count: 1, total: 7 };
    return [closedPeriodText(row), closedPeriodText({ ...row, not_closed: ['А','Б','В','Г','Д','Е'] }),
      closedPeriodText({ ...row, complete: true }), settingsAppliesFrom('', 'month'), settingsMin('ошибка'), settingsSnap(17)];
  });
  expect(labels).toEqual([expect.stringContaining('1 из 7'), expect.stringContaining('и ещё 1'),
    expect.stringContaining('у всех'), null, null, 15]);
});

test('повторная диагностика при уходе не показывает устаревший отказ', async ({ page }) => {
  const gate = Promise.withResolvers();
  let count = 0;
  const url = '**/api/selfcheck';
  await page.route(url, async r => { count++; await gate.promise; await fail(r, 'Отказ проверки'); });
  await open(page, 'system');
  const done = page.waitForResponse(url);
  try {
    await Promise.all([page.waitForRequest(url), click(page, '#sy-selfcheck')]);
    await click(page, '#sy-selfcheck');
    await open(page, 'overview');
    await expect(page.locator('#ov-versions')).toBeVisible();
  } finally { gate.resolve(); }
  await (await done).finished();
  expect(count).toBe(1);
  await expect(page.locator('#toast-host')).not.toContainText('Не удалось проверить');
});

test('обработка недоступного токена, неполного профиля и пустых шаблонов без внешних сообщений', async ({ page }) => {
  const url = '**/api/notify/config';
  await page.route(url, r => response(r.request().method() === 'GET' ? { config: {
    unreadable: ['notify_telegram_token'], email: { user: 'desk' }, ready: { email: true },
  } } : { changed: [] })(r));
  await page.route('**/api/notify/templates', response({}));
  await page.route('**/api/notify/telegram/check', response({ bot: {} }));
  await open(page, 'notify');
  await expect(page.locator('#st-body')).toContainText('Введите токен заново');
  await expect(page.locator('#st-body')).toContainText('Укажите пароль');
  await expect(page.locator('#st-body')).toContainText('Нет доступных шаблонов');
  await click(page, '#ne-test');
  await expect(page.locator('#ne-result')).toContainText('Укажите адрес');
  await click(page, '#nt-check');
  await expect(page.locator('#nt-result')).toContainText('@—');
  await page.fill('#nt-code', '012345');
  await click(page, '#nt-save');
  await toast(page, 'Настройки Telegram сохранены');
});

test('пустой шаблон открывает предпросмотр', async ({ page }) => {
  await page.route('**/api/notify/config', response({}));
  await page.route('**/api/notify/templates', response({ templates: [{ domain: 'night' }] }));
  await page.route('**/api/notify/templates/night/preview', response({ text: 'Предпросмотр отчёта' }));
  await open(page, 'notify');
  await expect(page.locator('#np-text')).toHaveValue('');
  await click(page, '#np-preview');
  await expect(page.locator('#modal')).toContainText('Предпросмотр отчёта');
});
