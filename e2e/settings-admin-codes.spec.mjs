import { expect, test } from './fixtures.mjs';
import { click, fail, open, toast, prepareAdmin } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);

const save = page => click(page, '#modal [data-save]');

test('скрытый вид заявления не пропадает при переименовании кода', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  data.active.payload.day_code_policy.TEST = { title: 'Выходной', carries_hours: false, doc_type: 'old' };
  await page.route('**/api/engine-settings', r => r.fulfill({ json: data }));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [{ code: 'old', active: false, name: 'Архив' }] } }));
  await open(page, 'docs');
  await expect(page.locator('#d-add-kind')).toBeVisible();
  await click(page, '[data-st=codes]');
  await click(page, '[data-cedit=TEST]');
  await expect(page.locator('#nc-doc')).toHaveValue('old');
  await page.locator('#nc-title').fill('Новое название');
  await save(page);
  await click(page, '[data-cedit=TEST]');
  await expect(page.locator('#nc-doc')).toHaveValue('old');
  await click(page, '#modal [data-cancel]');
  await click(page, '#cd-add');
  await expect(page.locator('#nc-doc option[value=old]')).toHaveCount(0);
});

test('после сбоя загрузки каталога код получает виды при повторном открытии', async ({ page }) => {
  await page.route('**/api/docs/kinds', r => fail(r, 'Ошибка каталога'));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [] } }), { times: 1 });
  await open(page, 'docs');
  await expect(page.locator('#d-add-kind')).toBeVisible();
  await Promise.all([page.waitForResponse('**/api/docs/kinds'), click(page, '[data-st=codes]')]);
  await expect(page.locator('#cd-add')).toBeVisible();
  await click(page, '[data-go=shifts]');
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [{ code: 'leave', name: 'Отпуск' }] } }));
  await click(page, '#st-body [data-go=codes]');
  await click(page, '#cd-add');
  await expect(page.locator('#nc-doc option[value=leave]')).toHaveCount(1);
});

test('изменение только отметок и заявления видно перед публикацией', async ({ page }) => {
  const data = await (await page.request.get('/api/engine-settings')).json();
  data.active.payload.day_code_policy.TEST = { title: 'Выходной', color: '#888888', carries_hours: false,
    punch_in: true, punch_out: true, doc_type: 'leave' };
  data.active.payload.day_code_policy.WORK = { title: 'Рабочий', color: '#888888', carries_hours: true,
    punch_in: true, punch_out: true };
  await page.route('**/api/engine-settings', r => r.fulfill({ json: data }));
  await open(page, 'codes');
  await click(page, '[data-cedit=TEST]');
  await page.locator('#nc-doc').selectOption('');
  await save(page);
  await click(page, '[data-cedit=WORK]');
  await page.locator('#nc-punch-in').uncheck();
  await page.locator('#nc-punch-out').uncheck();
  await save(page);
  await click(page, '[data-draft-publish]');
  await expect(page.locator('#pb-from')).toBeVisible();
  await expect(page.locator('#modal')).toContainText('заявление');
  await expect(page.locator('#modal')).toContainText('отметка прихода');
  await expect(page.locator('#modal')).toContainText('отметка ухода');
});

test('создание кода проверяет дубли, удаление отменяется или применяется к черновику', async ({ page }) => {
  await open(page, 'codes');
  const first = await page.locator('[data-cedit]').first().getAttribute('data-cedit');
  await click(page, '#cd-add');
  await save(page);
  await toast(page, 'Введите код');
  await page.locator('#nc-code').fill(first);
  await save(page);
  await toast(page, 'уже есть');
  await page.locator('#nc-code').fill(' tst');
  await page.locator('#nc-title').fill('Контроль');
  await save(page);
  await click(page, '[data-draft-diff]');
  await expect(page.locator('#modal')).toContainText('добавлен «TST»');
  await click(page, '#modal [data-ok]');
  await click(page, '[data-cdel=TST]');
  await click(page, '[data-no]');
  await click(page, '[data-cdel=TST]');
  await click(page, '[data-yes]');
  await expect(page.locator('[data-cedit=TST]')).toHaveCount(0);
  await click(page, '[data-tab=windows]');
  const window = page.locator('[data-win]').first();
  const key = await window.getAttribute('data-win');
  await click(page, '[data-tab=codes]');
  await click(page, '[data-cdel="' + key.split(' ')[0] + '"]');
  await expect(page.locator('#modal')).toContainText(key);
  await click(page, '[data-no]');
  await click(page, '[data-tab=windows]');
  await window.click();
  await page.locator('#nw-start').fill('01:00');
  await page.locator('#nw-end').fill('23:00');
  await save(page);
  await click(page, '[data-draft-diff]');
  await expect(page.locator('#modal')).toContainText('01:00–23:00');
  await click(page, '#modal [data-ok]');
  await click(page, '[data-windel="' + key + '"]');
  await click(page, '[data-yes]');
  await expect(page.locator('[data-win="' + key + '"]')).toHaveCount(0);
});

test('изменение приёма кодов УТ попадает в сравнение', async ({ page }) => {
  await open(page, 'codes');
  await page.locator('[data-cedit]').first().click();
  await click(page, '#nc-accepts_ut');
  await save(page);
  await click(page, '[data-draft-diff]');
  await expect(page.locator('#modal')).toContainText('принимает коды УТ');
});
