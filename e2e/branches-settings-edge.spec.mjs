import { test, expect } from './fixtures.mjs';
import { prepareAdmin, click, open, fail, toast } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);
const engine = '**/api/engine-settings';
const health = engine + '/health';
const settings = '**/api/settings';
const response = json => r => r.fulfill({ json });

const save = page => click(page, '#modal [data-save]');
const windowData = { start_minute: 480, end_minute: 960 };
async function withVersion(page, payload, screen = 'codes') {
  await page.route(engine, response({ active: { payload } }));
  await open(page, screen);
}

test('при недоступной зоне объекта расчёт показывает резервные границы и пустые порядки', async ({ page }) => {
  await page.route('**/api/health', response({}));
  await page.reload();
  await expect(page.locator('#view-today.active')).toBeVisible();
  await withVersion(page, {}, 'calc');
  await expect(page.locator('#cl-tz')).toHaveValue('');
  await expect(page.locator('#cl-cat-start')).toHaveValue('06:00');
  await expect(page.locator('#cl-cat-end')).toHaveValue('22:00');
  await expect(page.locator('#cl-cat-end')).toHaveAttribute('step', '900');
  await expect(page.locator('#cl-night-text')).toHaveText('—');
  await expect(page.locator('[data-order] .item')).toHaveCount(0);
  await expect(page.locator('[data-weight]')).toHaveCount(0);
  await click(page, '#st-search');
  await page.fill('#sp-q', 'часовой пояс');
  await expect(page.locator('#sp-res')).toContainText('Часовой пояс');
});

test('неполный вес, ограничители порядка и дата за пределами последнего закрытия', async ({ page }) => {
  await page.route(health, response({ periods: { last_closed_start: '2025-04-01', last_closed: { complete: true } } }));
  await withVersion(page, { weights: { ДЯ: null, ДН: 2 }, cascade_order: ['ДЯ', 'ДН'] }, 'calc');
  await expect(page.locator('[data-weight="ДЯ"]')).toHaveValue('1');
  const back = page.locator('[data-order=cascade] [data-dir="-1"]');
  await expect(back.first()).toBeDisabled();
  await back.last().click();
  await expect(back.first()).toHaveAttribute('data-move', 'ДН');
  await expect(back.first()).toBeDisabled();
  await click(page, '[data-draft-publish]');
  await page.fill('#pb-from', '2025-05-01');
  await page.locator('#pb-from').dispatchEvent('change');
  await expect(page.locator('#pb-preview')).toContainText('не затрагивается');
  await expect(page.locator('#pb-preview')).not.toContainText('закрыт у');
});

test('пересоздание тех же категорий без изменения часовых границ не публикуется', async ({ page }) => {
  await withVersion(page, { categories: [
    { start_minute: 360, end_minute: 1320, code: 'ДЯ' }, { start_minute: 1320, end_minute: 360, code: 'ДН' },
  ] }, 'calc');
  await page.fill('#cl-cat-start', '07:00');
  await page.locator('#cl-cat-start').dispatchEvent('change');
  await page.fill('#cl-cat-start', '06:00');
  await page.locator('#cl-cat-start').dispatchEvent('change');
  await expect(page.locator('[data-draft-bar]')).toContainText('Есть неопубликованные изменения');
  await click(page, '[data-draft-publish]');
  await toast(page, 'Черновик не отличается');
});

test('в пустой версии окно нельзя создать без кода', async ({ page }) => {
  await withVersion(page, {});
  await click(page, '[data-tab=windows]');
  await expect(page.locator('#cd-body')).toContainText('Окон нет');
  await click(page, '#cd-add');
  await expect(page.locator('#nw-code option')).toHaveCount(0);
  await save(page);
  await toast(page, 'Заполните код');
});

test('код без названия и окон можно исключить из черновика', async ({ page }) => {
  await withVersion(page, { day_code_policy: { А: {} } });
  await expect(page.locator('.cc-name')).toContainText('—');
  await click(page, '[data-cdel="А"]');
  await expect(page.locator('#modal')).toContainText('окон у кода нет');
  await click(page, '[data-yes]');
  await expect(page.locator('[data-cdel="А"]')).toHaveCount(0);
});

test('в режиме просмотра историческое окно без часов не редактируется', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'settings.edit'); });
  await withVersion(page, { day_code_policy: { Д: {} }, windows: { Д: windowData } });
  await click(page, '[data-tab=windows]');
  await expect(page.locator('[data-label="Часов"]')).toContainText('—');
  await expect(page.locator('[data-windel]')).toHaveCount(0);
});

test('если у кода сняли часы, старое окно остаётся доступно для просмотра', async ({ page }) => {
  await withVersion(page, { day_code_policy: { А: { carries_hours: false } }, windows: { 'А 8': windowData } });
  await click(page, '[data-tab=windows]');
  await click(page, '[data-win="А 8"]');
  await expect(page.locator('#nw-code')).toHaveValue('А');
  await save(page);
  await toast(page, 'Окно положено только коду');
});

test('историческое окно без исходного кода не переезжает к первому доступному коду', async ({ page }) => {
  await withVersion(page, { day_code_policy: { Я: { carries_hours: true } }, windows: { 'А 8': windowData } });
  await click(page, '[data-tab=windows]');
  await click(page, '[data-win="А 8"]');
  await save(page);
  await toast(page, 'Такого кода нет');
  await expect(page.locator('[data-win="А 8"]')).toHaveCount(1);
});

for (const field of ['start', 'end']) {
  test('пустое время не приравнивается к полуночи, поле ' + field, async ({ page }) => {
    await withVersion(page, { day_code_policy: { Я: { carries_hours: true } }, windows: { 'Я 8': windowData } });
    await click(page, '[data-tab=windows]');
    await click(page, '[data-win="Я 8"]');
    await page.fill('#nw-' + field, '');
    await save(page);
    await expect(page.locator('#nw-preview')).toContainText('Укажите начало и конец');
    await toast(page, 'Укажите начало и конец');
    await expect(page.locator('[data-draft-publish]')).toBeDisabled();
  });
}

test('без действующей версии добавление группы недоступно, базовый цикл независим', async ({ page }) => {
  await page.route(engine, response({ active: null }));
  await open(page, 'groups');
  await expect(page.locator('#g-add')).toBeDisabled();
  await expect(page.locator('#b-save')).toBeEnabled();
});

for (const next of ['template', 'screen', 'back', 'change', 'repeat', 'reject']) {
  test('ответ старого предпросмотра после переключения не открывает модальное окно, вариант ' + next, async ({ page }) => {
    const gate = Promise.withResolvers();
    const templates = '**/api/notify/templates';
    const url = templates + '/night/preview';
    await page.route('**/api/notify/config', response({ config: {} }));
    await page.route(templates, response({ templates: [
      { domain: 'night', text: 'Текст ночи', title: 'Ночная служба' },
      { domain: 'tasks', text: 'Текст задачи', title: 'Поручения' },
    ] }));
    await page.route(url, response({ text: 'Актуальный просмотр' }));
    await page.route(url, async r => {
      await gate.promise;
      if (next === 'reject') await fail(r, 'Устаревший отказ');
      else await r.fulfill({ json: { text: 'Предпросмотр ночи' } });
    }, { times: 1 });
    await open(page, 'notify');
    const [request] = await Promise.all([page.waitForRequest(url), click(page, '#np-preview')]);
    try {
      if (next === 'change' || next === 'reject') {
        await page.fill('#np-text', 'Обновлённый текст');
      } else if (next === 'repeat') {
        await page.locator('#np-preview').press('Enter');
        await expect(page.locator('#modal')).toContainText('Актуальный просмотр');
        await page.keyboard.press('Escape');
      } else if (next === 'template' || next === 'back') {
        await page.selectOption('#np-domain', 'tasks');
        await expect(page.locator('#np-text')).toHaveValue('Текст задачи');
        if (next === 'back') await page.selectOption('#np-domain', 'night');
      } else {
        await page.locator('[data-st=docs]').press('Enter');
        await expect(page.locator('#d-company')).toBeVisible();
      }
    } finally { gate.resolve(); }
    await (await request.response()).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('#modal-backdrop')).toBeHidden();
    await expect(page.locator('#toast-host')).not.toContainText('Устаревший отказ');
  });
}
