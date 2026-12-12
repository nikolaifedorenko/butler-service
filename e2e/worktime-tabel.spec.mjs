import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.beforeEach(async ({ page }) => prepare(page));
const save = page => click(page, '#modal [data-save]');

test('табель сообщает об ошибке чтения и прокручивает к текущей дате только в её месяце', async ({ page }) => {
  await page.route('**/api/tabel?*', r => fail(r, 'Ошибка табеля'), { times: 1 });
  await open(page, 'timesheet');
  await expect(page.locator('#tb-body')).toContainText('Ошибка табеля');
  await click(page, '#tb-next');
  await expect(page.locator('#tb-body table')).toBeVisible();
  await click(page, '#tb-today');
  await toast(page, 'не входит в открытый период');
  await click(page, '#tb-prev');
  const today = page.locator('#tb-body th.today');
  await expect(today).toBeAttached();
  await click(page, '#tb-today');
  await expect(today).toHaveClass(/flash-today/);
});

test('очистка диапазона требует явного выбора и повторяет те же даты после отказа', async ({ page }) => {
  await page.route('**/api/tabel?*', async r => {
    const data = await (await r.fetch()).json();
    data.codes.push({ code: 'БЧ', title: 'Без окна', carries_hours: true });
    for (const row of data.rows) delete row.cells[data.days[0]];
    await r.fulfill({ json: data });
  });
  await open(page, 'timesheet');
  const cell = page.locator('#tb-body td.edit[data-d$="-01"]').first();
  const first = await cell.getAttribute('data-d');
  const id = Number(await cell.getAttribute('data-e'));
  await cell.click();
  await expect(page.locator('#tc-sel')).toContainText('не заполнена');
  await expect(page.locator('.tc-chip.off').filter({ hasText: 'БЧ' })).toHaveAttribute('title', /рабочее окно/);
  await save(page);
  await toast(page, 'Выберите значение');
  await click(page, '.tc-chip.clear');
  await expect(page.locator('#tc-sel')).toContainText('будет очищена');
  await page.locator('#tc-until').fill('3');
  const url = '**/api/tabel/bulk';
  const dates = [first, first.slice(0, 8) + '02', first.slice(0, 8) + '03'];
  await page.route(url, r => r.fulfill({ json: { ok: true, warnings: ['Нужен пересчёт'] } }));
  await page.route(url, r => r.fulfill({ json: { ok: false, errors: [{ date: dates[1], detail: 'День закрыт' }] } }), { times: 1 });
  await page.route(url, r => fail(r, 'Отказ записи'), { times: 1 });
  for (const msg of ['Отказ записи', 'Ничего не записано', 'Нужен пересчёт']) {
    const [req] = await Promise.all([page.waitForRequest(url), save(page)]);
    expect(req.postDataJSON()).toMatchObject({ employee_ids: [id], dates, code: '', hours: 0 });
    await toast(page, msg);
  }
  await expect(page.locator('#tc-until')).toHaveValue('1');
  await expect(page.locator('#tc-sel')).toContainText('не заполнена');
});

test('заполнение из циклов позволяет повторить запрос с выбранным режимом', async ({ page }) => {
  await open(page, 'timesheet');
  await click(page, '#tb-fill');
  await page.locator('#tf-mode').selectOption('all');
  const url = '**/api/tabel/fill-from-cycles';
  await page.route(url, r => r.fulfill({ json: { written: 8, skipped: 2, warnings: [] } }));
  await page.route(url, r => fail(r, 'Ошибка цикла'), { times: 1 });
  await save(page);
  await toast(page, 'Ошибка цикла');
  const [req] = await Promise.all([page.waitForRequest(url), save(page)]);
  expect(req.postDataJSON().overwrite).toBe(true);
  await toast(page, 'Заполнено ячеек: 8, пропущено: 2');
});

test('сброс ограничен выбранным сотрудником и сообщает о незаполненных днях', async ({ page }) => {
  await open(page, 'timesheet');
  const url = '**/api/tabel/reset';
  await page.route(url, r => r.fulfill({ json: { cleared: 2, written: 1, locked_skipped: [1], uncovered_total: 1,
    uncovered: [{ employee: 'Иванов', date: '2026-12-01' }] } }));
  await page.route(url, r => fail(r, 'Сброс недоступен'), { times: 1 });
  for (const msg of ['Сброс недоступен', 'остались пустыми: 1']) {
    await click(page, '#tb-reset');
    const [id] = await page.locator('#tr-emp').selectOption({ index: 1 });
    await click(page, '#modal [data-ok]');
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-yes]')]);
    expect(req.postDataJSON().employee_ids).toEqual([Number(id)]);
    await toast(page, msg);
  }
});
