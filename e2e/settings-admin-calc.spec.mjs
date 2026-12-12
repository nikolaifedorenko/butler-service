import { expect, test } from './fixtures.mjs';
import { click, fail, open, toast, prepareAdmin } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);

const health = '**/api/engine-settings/health';
const modifiers = '**/api/engine-settings/modifiers?*';

test('черновик расчёта показывает границы дня, веса и порядок до публикации', async ({ page }) => {
  await page.route(health, r => r.fulfill({ json: { checks: [], periods: {
    current: { start: '2027-03-01', end: '2027-03-15' }, last_closed_start: '2027-02-16',
    last_closed: { start: '2027-02-16', closed_count: 2, total: 8, complete: false, not_closed: ['А', 'Б', 'В', 'Г', 'Д', 'Е'] },
  } } }));
  await open(page, 'calc');
  await expect(page.locator('#st-body')).toContainText('и ещё 1');
  await click(page, '#cl-gran [data-v=month]');
  await click(page, '#cl-gran [data-v=half_month]');
  await page.locator('#cl-cat-start').fill('07:00');
  await page.locator('#cl-cat-end').fill('21:00');
  await expect(page.locator('#cl-night-text')).toHaveText('21:00–07:00');
  await page.locator('#cl-late').fill('17');
  await page.locator('#cl-late').blur();
  const weight = page.locator('[data-weight]').first();
  await weight.fill('3');
  await weight.blur();
  await expect(weight).toHaveValue('3');
  for (const key of ['cascade', 'placement']) {
    const items = page.locator('[data-order=' + key + '] [data-dir="1"]');
    const code = await items.first().getAttribute('data-move');
    await items.first().click();
    await expect(items.nth(1)).toHaveAttribute('data-move', code);
    await page.locator('[data-order=' + key + '] [data-dir="-1"]').nth(1).click();
    await expect(items.first()).toHaveAttribute('data-move', code);
  }
  await click(page, '[data-draft-publish]');
  await expect(page.locator('#modal')).toContainText('Дневные часы');
  const from = page.locator('#pb-from');
  await from.fill('2027-02-12');
  await expect(page.locator('#pb-preview')).toContainText('16.02.2027');
  await expect(page.locator('#pb-preview')).toContainText('будет пересчитан');
  await expect(page.locator('#pb-preview')).toContainText('закрыт у 2 из 8');
  await page.locator('#pb-note').fill('Проверка черновика');
  const url = '**/api/engine-settings';
  await page.route(url, r => fail(r, 'Версия устарела'));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  expect(req.postDataJSON()).toMatchObject({ valid_from: '2027-02-12', payload: { period_granularity: 'half_month' } });
  await toast(page, 'Версия устарела');
  await expect(from).toHaveValue('2027-02-12');
  expect(req.postDataJSON().payload.late_limit_minutes).toBe(17);
  await page.unroute(url);
  await page.route(url, r => r.fulfill({ json: { applies_from: '2027-02-16', period: { closed: true } } }), { times: 1 });
  await click(page, '#modal [data-save]');
  await toast(page, 'Действуют с 16.02.2027');
  await expect(page.locator('#cl-late')).toBeVisible();
  await expect(page.locator('[data-draft-publish]')).not.toBeVisible();
});

test('диагностика без замечаний и пересчёт закрытого периода', async ({ page }) => {
  await page.route(health, r => r.fulfill({ json: { on: '2027-02-01', checks: [],
    upcoming: [{ kind: 'version', date: '2027-03-01', screen: 'system', text: 'Весенняя версия' }],
    periods: {
    last_closed: { start: '2027-01-01', total: 7, complete: true, recalc_available: true },
  } } }));
  await open(page, 'overview');
  await expect(page.locator('#st-body')).toContainText('Конфигурация здорова');
  await expect(page.locator('#st-body')).toContainText('Весенняя версия');
  await click(page, '#ov-calc');
  await expect(page.locator('#st-body')).toContainText('закрыт у всех (7) · доступен пересчёт');
});

test('недоступные переопределения не выдаются за нулевое количество', async ({ page }) => {
  await page.route(modifiers, r => fail(r, 'Сбой загрузки правил'), { times: 1 });
  await open(page, 'pay');
  await expect(page.locator('#st-body')).toContainText('Сбой загрузки правил');
  await expect(page.locator('#st-body')).not.toContainText('переопределений в месяце: 0');
  await page.locator('#st-body').getByRole('button', { name: 'Повторить' }).click();
  await expect(page.locator('#py-add')).toBeVisible();
});

test('глобальные правила отображаются в сравнении черновика', async ({ page }) => {
  await open(page, 'pay');
  const picker = page.locator('select[data-gd=plan_equals_fact]');
  await picker.selectOption(await picker.inputValue() === 'yes' ? 'no' : 'yes');
  await page.locator('label:has(input[data-gd]) .sl').first().click();
  await click(page, '[data-draft-diff]');
  await expect(page.locator('#modal')).toContainText('глобально');
  await click(page, '#modal [data-ok]');
  await click(page, '[data-draft-reset]');
  await click(page, '[data-yes]');
  await click(page, '#st-body [data-go=codes]');
  await expect(page.locator('#cd-add')).toBeVisible();
});

test('правила месяца, проверитель и отказ удаления', async ({ page }) => {
  const mod = { id: 72, name: 'plan_equals_fact', value: 'yes', employee_id: 99999, period_start: '2027-03-01' };
  await page.route(modifiers, r => r.fulfill({ json: [mod] }));
  await open(page, 'pay');
  await expect(page.locator('#st-body')).toContainText('сотрудник #99999');
  await expect(page.locator('#st-body')).toContainText('весь период с 01.03.2027');
  await click(page, '#py-next');
  await click(page, '#py-prev');
  const remove = async () => {
    await click(page, '[data-del="72"]');
    await click(page, '[data-yes]');
  };
  const url = '**/api/engine-settings/modifiers/72';
  await page.route(url, r => r.fulfill({ json: { ok: true } }));
  await page.route(url, r => fail(r, 'Отказ удаления'), { times: 1 });
  await remove();
  await toast(page, 'Отказ удаления');
  await remove();
  await toast(page, 'Переопределение удалено');
  await click(page, '[data-add=plan_equals_fact]');
  const scope = page.locator('#wz-scope');
  await scope.selectOption(await scope.locator('option[value^="e:"]').first().getAttribute('value'));
  await page.route('**/api/engine-settings/modifiers', r => fail(r, 'Отказ правила'));
  await click(page, '#modal [data-save]');
  await toast(page, 'Отказ правила');
  await click(page, '#modal [data-cancel]');
  await click(page, '[data-check=plan_equals_fact]');
  await click(page, '#rs-out [data-all]');
  await expect(page.locator('#rs-out .rule-card')).toHaveCount(4);
  await click(page, '#modal [data-close]');
  await page.route('**/api/engine-settings/rules/resolve?*', r => fail(r, 'Правила недоступны'));
  await click(page, '#py-resolve2');
  await expect(page.locator('#rs-out')).toContainText('Правила недоступны');
  await click(page, '#modal [data-close]');
  await click(page, '#st-body [data-go=calendar]');
  await expect(page.locator('#cl-add')).toBeVisible();
});

test('обзор повторяет запрос диагностики после ошибки загрузки оболочки', async ({ page }) => {
  await page.route('**/api/settings', r => fail(r, 'Нет настроек'), { times: 1 });
  await page.route(health, r => fail(r, 'Нет диагностики'), { times: 1 });
  await open(page, 'overview');
  await expect(page.locator('#ov-calc')).toBeVisible();
});

test('мастер сохраняет правило группы на месяц и открывает проверитель', async ({ page }) => {
  await open(page, 'pay');
  await click(page, '#py-add');
  const scope = page.locator('#wz-scope');
  const group = await scope.locator('option[value^="g:"]').first().getAttribute('value');
  await scope.selectOption(group);
  await page.locator('#wz-date').fill('2027-03-17');
  const url = '**/api/engine-settings/modifiers';
  await page.route(url, r => r.fulfill({ json: { ok: true } }));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  expect(req.postDataJSON()).toMatchObject({ group: group.slice(2), employee_id: null, date: null, period_start: '2027-03-01' });
  await toast(page, 'Правило сохранено');
  await click(page, '#py-resolve');
  await expect(page.locator('#rs-date')).toBeVisible();
});

test('после обновления списка экранов выбирается первый доступный раздел', async ({ page }) => {
  await open(page, 'calc');
  await expect(page.locator('#cl-late')).toBeVisible();
  await page.evaluate(async () => {
    const { state } = await import('/static/js/core.js');
    const { settingsRenderScreen } = await import('/static/js/modules/settings.js');
    state.settingsScreens = state.settingsScreens.filter(s => s.id !== 'calc');
    await settingsRenderScreen();
  });
  await expect(page.locator('#ov-calc')).toBeVisible();
  await expect(page).toHaveURL(/settings\/overview$/);
});
