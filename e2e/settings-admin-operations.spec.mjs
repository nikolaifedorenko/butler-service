import { expect, test } from './fixtures.mjs';
import { click, fail, open, toast, prepareAdmin } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);

test('реквизиты и переключатели сохраняют введённое после отказа', async ({ page }) => {
  await page.route('**/api/settings', r => r.request().method() === 'GET'
    ? r.fulfill({ json: { items: [{ key: 'flag', type: 'bool', value: false }], doc: {} } })
    : fail(r, 'Отказ правил'));
  await page.route('**/api/docs/kinds', r => r.fulfill({ json: { kinds: [], placeholders: { today: 'Сегодня' } } }));
  await page.route('**/api/settings/doc', r => fail(r, 'Отказ реквизитов'));
  await open(page, 'docs');
  await click(page, '#d-kind-help');
  await expect(page.locator('#modal')).toContainText('{today}');
  await click(page, '#modal [data-ok]');
  await page.locator('#d-company').fill('Гостиница');
  await click(page, '#d-save');
  await toast(page, 'Отказ реквизитов');
  await expect(page.locator('#d-company')).toHaveValue('Гостиница');
  await click(page, 'label:has([data-k=flag]) .sl');
  const [req] = await Promise.all([page.waitForRequest('**/api/settings'), click(page, '#dc-save')]);
  expect(req.postDataJSON()).toEqual([{ key: 'flag', value: '1' }]);
  await toast(page, 'Отказ правил');
  await expect(page.locator('#dc-save')).toBeEnabled();
});

test('архив смен обрабатывает отказы и показывает перенесённую смену', async ({ page }) => {
  const shift = { id: 81, code: 'D', name: 'Смена', kind: 'work', start_time: '09:00', end_time: '17:00', archived: false };
  await page.route('**/api/shift-types?include_archived=true', r => r.fulfill({ json: [shift] }));
  const path = '**/api/shift-types/81';
  await page.route(path, r => {
    shift.archived = true;
    return r.fulfill({ json: { archived: true } });
  });
  await page.route(path, r => fail(r, 'Смена занята'), { times: 1 });
  await page.route(path + '/restore', r => fail(r, 'Код занят'));
  await open(page, 'shifts');
  await click(page, '#sh-new');
  await expect(page.locator('#modal [data-save]')).toBeVisible();
  await click(page, '#modal [data-cancel]');
  const archive = async () => {
    await click(page, '[data-archive="81"]');
    await click(page, '[data-yes]');
  };
  await archive();
  await toast(page, 'Смена занята');
  await archive();
  await toast(page, 'Смена перенесена');
  await expect(page.locator('[data-archive="81"]')).toHaveCount(0);
  await click(page, '[data-stab=archived]');
  await click(page, '[data-restore="81"]');
  await toast(page, 'Код занят');
  await expect(page.locator('[data-restore="81"]')).toBeVisible();
});

for (const target of ['employees', 'schedule']) {
  test('группы показывают сотрудников вне реестра и открывают ' + target, async ({ page }) => {
    await page.route('**/api/settings/base', r => fail(r, 'Ошибка цикла'));
    await open(page, 'groups');
    await click(page, '#b-save');
    await toast(page, 'Ошибка цикла');
    if (target === 'employees') {
      const row = page.locator('#st-body tr').filter({ has: page.locator('td.num').filter({ hasText: /^[1-9]/ }) }).first();
      const group = await row.locator('b').innerText();
      await row.locator('[data-gdel]').click();
      await click(page, '[data-yes]');
      await expect(page.locator('#st-body .badge.danger').filter({ hasText: group })).toBeVisible();
    }
    await click(page, '#st-body [data-nav=' + target + ']');
    await expect(page.locator(target === 'employees' ? '#view-employees.active' : '#view-grafik.active')).toBeVisible();
  });
}
