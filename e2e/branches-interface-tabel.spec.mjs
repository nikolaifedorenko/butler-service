import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const table = '**/api/tabel?*';
const save = page => click(page, '#modal [data-save]');
const cells = page => page.locator('#tb-body td.edit');

test.beforeEach(async ({ page }) => prepare(page));

async function setup(page) {
  const data = await (await page.request.get('/api/tabel?year=2026&month=11')).json();
  data.rows = data.rows.slice(0, 2);
  data.rows[0].lock = 'locked';
  data.rows[1].lock = 'last_closed';
  data.rows[1].cells = Object.fromEntries(['cycle', 'manual'].map((source, i) =>
    [data.days[i], { value: 'Старый', source, code: 'Старый' }]));
  data.codes.push({ code: 'НО', title: '', carries_hours: false, doc_type: 'old_doc' });
  await page.route(table, r => r.fulfill({ json: data }));
  await page.evaluate(() => { Object.assign(window.state, { year: 2026, month: 11 }); });
  return data;
}

test('запрет правки, последний закрытый период и старые коды без плашки', async ({ page }) => {
  const data = await setup(page);
  data.values = [];
  data.windows = null;
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'employees.view'); });
  await open(page, 'timesheet');
  await expect(page.locator('#tb-body td.who').first()).toContainText('закрыт');
  await expect(page.locator('#tb-body td.who-click')).toHaveCount(0);
  await expect(page.locator('#tb-body tbody tr').first().locator('td.edit')).toHaveCount(0);
  for (const [index, text] of [[0, 'из циклов'], [1, 'вручную']]) {
    await cells(page).nth(index).click();
    await expect(page.locator('#modal')).toContainText('период закрыт');
    await expect(page.locator('#tc-sel')).toContainText(text);
    await expect(page.locator('#modal')).toContainText('окон в справочнике нет');
    await page.keyboard.press('Escape');
  }
  await cells(page).nth(2).click();
  await click(page, '.tc-chip[data-code="НО"]');
  await expect(page.locator('#tc-doc-name')).toHaveText('old_doc');
  await click(page, '#tc-print');
  await toast(page, 'Сначала сохраните код дня');
});

test('часы передаются числом, предупреждение видно даже после исчезновения строки', async ({ page }) => {
  const data = await setup(page);
  data.codes.push({ code: 'ОК', title: 'Рабочий', carries_hours: true });
  data.values = ['ОК 7,5'];
  data.windows = {};
  await open(page, 'timesheet');
  await cells(page).first().click();
  await click(page, '.tc-chip[data-code="ОК"]');
  await page.locator('#tc-until').fill('');
  const url = '**/api/tabel/cell';
  await page.route(url, r => { data.rows = []; return r.fulfill({ json: { warning: 'Изменение штата' } }); });
  const [req] = await Promise.all([page.waitForRequest(url), save(page)]);
  expect(req.postDataJSON()).toMatchObject({ code: 'ОК', hours: 7.5, date: data.days[0] });
  await toast(page, 'Изменение штата');
  await expect(page.locator('#tb-body')).toContainText('Нет сотрудников');
});

test('массовая запись без предупреждений и сброс всех сотрудников за половину месяца', async ({ page }) => {
  const data = await setup(page);
  data.half = 1;
  data.days = data.days.slice(0, 15);
  await open(page, 'timesheet');
  await cells(page).first().click();
  await click(page, '.tc-chip.clear');
  await page.locator('#tc-until').fill('2');
  await page.route('**/api/tabel/bulk', r => r.fulfill({ json: { ok: true } }));
  await save(page);
  await toast(page, 'Табель сохранён');
  await expect(page.locator('#tc-until')).toHaveValue('1');
  await page.keyboard.press('Escape');
  await click(page, '#tb-reset');
  await expect(page.locator('#modal')).toContainText('половина 1');
  await click(page, '#modal [data-ok]');
  const url = '**/api/tabel/reset';
  await page.route(url, r => r.fulfill({ json: { cleared: 3, written: 3 } }));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-yes]')]);
  expect(req.postDataJSON()).toMatchObject({ employee_ids: null, half: 1 });
  await toast(page, 'очищено ручных ячеек: 3');
});

test('предупреждения при заполнении из циклов перечисляются в уведомлении', async ({ page }) => {
  await open(page, 'timesheet');
  await click(page, '#tb-fill');
  await page.route('**/api/tabel/fill-from-cycles', r => r.fulfill({ json: { written: 1, skipped: 1, warnings: ['День заблокирован'] } }));
  await save(page);
  await expect(page.locator('#toast-host .toast.warn')).toContainText('День заблокирован');
});

for (const [view, url, selector] of [['timesheet', table, '#tb-body'], ['mgmt', '**/api/mgmt?*', '#ut-body'],
  ['fact', '**/api/fact/month?*', '#fm-body']]) {
  test('отказ первого запроса не скрывает повторно открытый слой ' + view, async ({ page }) => {
    const gate = Promise.withResolvers();
    await page.route(url, async r => { await gate.promise; return fail(r, 'Запоздалый отказ'); }, { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(url), open(page, view)]);
    try {
      await Promise.all([page.waitForResponse(url), open(page, view)]);
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await expect(page.locator(selector)).toBeVisible();
    await expect(page.locator(selector)).not.toContainText('Запоздалый отказ');
  });
}

test('переход из графика в табель не открывает ячейку удалённого из периода сотрудника', async ({ page }) => {
  await open(page, 'schedule');
  await page.locator('#grid-host .cellbtn:enabled').first().click();
  await page.route(table, async route => {
    const data = await (await route.fetch()).json();
    const employee = await page.evaluate(() => window.state.pendingTabelCell.emp);
    data.rows = data.rows.filter(r => r.employee.id !== employee).map(r => ({ ...r, missing_days: null }));
    await route.fulfill({ json: data });
  });
  await click(page, '#cell-tabel');
  await expect(page.locator('#tb-body table')).toBeVisible();
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});
