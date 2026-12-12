import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/**', route => route.request().method() === 'GET'
    ? route.continue() : fail(route, 'Запись не предусмотрена сценарием'));
});

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });
const click = (page, selector) => page.locator(selector).click();
const open = (page, screen) => page.goto('/#/settings/' + screen);

const engine = '**/api/engine-settings';
const oldUrl = engine + '?version_id=90';
async function versions(page) {
  const data = await (await page.request.get('/api/engine-settings')).json();
  const current = { ...data.active, id: 91, valid_from: '2027-02-01', created_at: '2027-01-24T12:00:00' };
  const old = { id: 90, valid_from: '2027-01-01', created_at: '2026-12-29T12:00:00', note: 'Архив',
    payload: { ...current.payload, late_limit_minutes: 47 } };
  await page.route(engine, route => route.fulfill({ json: { ...data, active: current, versions: [current, old] } }));
  await page.route(oldUrl, route => route.fulfill({ json: { active: old } }));
}

test('запоздавшее восстановление не заменяет экран после ухода из системы', async ({ page }) => {
  await versions(page);
  const gate = Promise.withResolvers();
  await page.route(oldUrl, async route => {
    await gate.promise;
    await route.fallback();
  }, { times: 1 });
  await open(page, 'system');
  try {
    await Promise.all([page.waitForRequest(oldUrl), click(page, '[data-rollback="90"]')]);
    await click(page, '[data-st=overview]');
    await expect(page.locator('#ov-calc')).toBeVisible();
  } finally {
    const response = page.waitForResponse(oldUrl);
    gate.resolve();
    await (await response).finished();
  }
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator('#ov-calc')).toBeVisible();
  expect(await page.evaluate(async () => (await import('/static/js/modules/settings.js')).settingsUI.draft)).toBeNull();
});

test('система восстанавливает прошлую версию только в черновик', async ({ page }) => {
  await versions(page);
  await open(page, 'system');
  await click(page, '#sy-versions');
  await click(page, '#modal [data-ok]');
  await click(page, '[data-rollback="91"]');
  await toast(page, 'Эта версия и так действует');
  await page.route(oldUrl, r => fail(r, 'Версия недоступна'), { times: 1 });
  await click(page, '[data-rollback="90"]');
  await toast(page, 'Версия недоступна');
  await click(page, '[data-show="90"]');
  await expect(page.locator('#modal pre')).toContainText('"late_limit_minutes": 47');
  await click(page, '#modal [data-ok]');
  await click(page, '[data-rollback="90"]');
  await expect(page.locator('#cl-late')).toHaveValue('47');
  await expect(page.locator('[data-draft-publish]')).toBeEnabled();
  await click(page, '[data-st=docs]');
  await click(page, '[data-no]');
  await expect(page.locator('#cl-late')).toHaveValue('47');
  await click(page, '[data-st=docs]');
  await click(page, '[data-yes]');
  await expect(page.locator('#dicts-body')).toBeVisible();
});

test('обзор показывает историю, разницу версий и ошибки чтения', async ({ page }) => {
  await versions(page);
  await open(page, 'overview');
  await click(page, '#ov-versions');
  await page.route(oldUrl, r => fail(r, 'Ошибка истории'), { times: 1 });
  await click(page, '[data-ver="90"]');
  await toast(page, 'Ошибка истории');
  await click(page, '[data-ver="90"]');
  await expect(page.locator('#modal pre')).toContainText('late_limit_minutes');
  await click(page, '#modal [data-ok]');
  await page.route(oldUrl, r => fail(r, 'Ошибка сравнения'), { times: 1 });
  await click(page, '#ov-compare');
  await toast(page, 'Ошибка сравнения');
  await click(page, '#ov-compare');
  await expect(page.locator('#modal')).toContainText('Лимит опоздания');
});

test('быстрые действия обзора открывают нужную форму', async ({ page }) => {
  await open(page, 'overview');
  for (const [button, input, close] of [['wizard', 'wz-date', 'cancel'], ['resolve', 'rs-date', 'close'],
    ['code', 'nc-code', 'cancel'], ['window', 'nw-code', 'cancel']]) {
    await click(page, '#ov-' + button);
    await expect(page.locator('#' + input)).toBeVisible();
    await click(page, '#modal [data-' + close + ']');
  }
});

test('история без предшественника, повтор загрузки и поиск с клавиатуры', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  await page.route(engine, r => r.fulfill({ json: { ...data, versions: [data.active] } }));
  await page.route(engine, r => fail(r, 'Ошибка версий'), { times: 1 });
  await open(page, 'overview');
  await expect(page.locator('#st-body')).toContainText('Ошибка версий');
  await click(page, '#st-retry');
  await click(page, '#ov-compare');
  await toast(page, 'Предыдущей версии нет');
  await click(page, '#st-search');
  const q = page.locator('#sp-q');
  await q.fill('код');
  await q.press('ArrowDown');
  await expect(page.locator('#sp-res .sel')).toHaveAttribute('data-i', '1');
  await q.press('ArrowUp');
  await expect(page.locator('#sp-res .sel')).toHaveAttribute('data-i', '0');
});

test('диагностика различает ошибку запроса и ответ сервера', async ({ page }) => {
  await page.route('**/api/selfcheck', r => fail(r, 'Сбой'));
  await open(page, 'system');
  await click(page, '#sy-selfcheck');
  await toast(page, 'Не удалось проверить состояние');
  for (const ok of [false, true]) {
    await page.route('**/api/selfcheck', r => r.fulfill({ json: { ok } }), { times: 1 });
    await click(page, '#sy-selfcheck');
    await expect(page.locator('#modal')).toContainText(ok ? 'Система работает' : 'Часть функций');
    await click(page, '#modal .modal-foot button');
  }
  await click(page, '#st-body [data-nav=access]');
  await expect(page.locator('#ac-tabs')).toBeVisible();
});

test('журнал сохраняет фильтр при листании и выгрузке CSV', async ({ page }) => {
  await page.route('**/api/engine-settings/health', async r => {
    const response = await r.fetch();
    await r.fulfill({ json: { ...await response.json(), recent: [{ title: 'Новая версия' }] } });
  });
  const path = '**/api/audit?*';
  await page.route(path, r => r.fulfill({ json: { total: 501, items: [], actions: [] } }));
  await open(page, 'system');
  await click(page, '#st-body [data-nav=audit]');
  await page.locator('#af-q').fill('смена');
  const query = async button => {
    const [req] = await Promise.all([page.waitForRequest(path), click(page, button)]);
    return new URL(req.url()).searchParams;
  };
  const first = await query('#af-go');
  const next = await query('#au-next');
  expect(next.get('offset')).toBe(first.get('limit'));
  expect(next.get('q')).toBe('смена');
  await expect(page.locator('#au-prev')).toBeEnabled();
  expect((await query('#au-prev')).get('offset')).toBe('0');
  const csv = '**/api/audit/csv?*';
  await page.route(csv, r => r.fulfill({ body: 'id,action' }));
  const [file, req] = await Promise.all([page.waitForEvent('download'), page.waitForRequest(csv), click(page, '#au-csv')]);
  expect(file.suggestedFilename()).toBe('audit.csv');
  expect(new URL(req.url()).searchParams.get('q')).toBe('смена');
});
