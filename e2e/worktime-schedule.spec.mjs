import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.beforeEach(async ({ page }) => prepare(page));

async function grid(page) {
  const { year, month } = await page.evaluate(() => ({ year: window.state.year, month: window.state.month }));
  const data = await (await page.request.get('/api/schedule?year=' + year + '&month=' + month)).json();
  const type = (await (await page.request.get('/api/shift-types')).json()).find(t => t.kind === 'work');
  type.color = '#123456';
  await page.route('**/api/shift-types', r => r.fulfill({ json: [type] }));
  await page.evaluate(t => { window.state.shiftTypes = [t]; }, type);
  const [one, two, three, four] = data.days.map(d => d.date);
  const [person, other] = data.rows;
  data.rows = [person, other];
  person.blocks = [{ group: 'Дежурные', start: one, end: null }];
  other.blocks = [];
  // У соседней строки нет такой же смены с серверным цветом, перекрывающим легенду.
  other.cells = { [one]: { absences: [{ whole_shift: true, kind: { name: 'Выходной за часы', color: '#223344' } }] } };
  other.employee.schedule_group = '';
  const kind = { name: 'Отлучка', doc_type: 'timeoff' };
  const manual = { start_hm: '21:15', end_hm: '06:45', source: 'manual' };
  const tabel = { code: 'Я', value: 'Я 8' };
  person.cells = {
    [one]: { tabel, shifts: [manual], absences: [
      { id: 601, start_hm: '22:00', end_hm: '22:30', kind },
      { id: 602, start_hm: '23:00', end_hm: '23:30', kind },
    ] },
    [two]: { tabel, shifts: [{ start_hm: type.start_time, end_hm: type.end_time }] },
    [three]: { employed: false },
    [four]: { tabel: { code: 'В', value: 'В' }, editable: true, shifts: [] },
  };
  await page.route('**/api/schedule?*', r => r.fulfill({ json: data }));
  await open(page, 'schedule');
  await expect(page.locator('#grid-host .group-row').first()).toContainText('Дежурные');
  const cell = day => page.locator('#grid-host .cellbtn[data-emp="' + person.employee.id + '"][data-date="' + day + '"]');
  return { manual: cell(one), regular: cell(two), free: cell(four), type, id: person.employee.id, date: one };
}

test('график без готовых цветов использует словарь и показывает сотрудников без группы', async ({ page }) => {
  const { regular, manual, type } = await grid(page);
  await expect(page.locator('#grid-host .group-row').last()).toContainText('Без группы');
  await expect(page.locator('#grid-host .cellbtn.inactive').first()).toBeDisabled();
  await expect(page.locator('#grid-host .dayoff')).toHaveCSS('border-top-color', 'rgba(34, 51, 68, 0.6)');
  await expect(manual).toContainText('21:15–06:45');
  await expect(page.locator('#grid-legend')).toContainText('Я');
  const chip = page.locator('#grid-legend .chip').filter({ hasText: type.code + ' ·' }).first();
  await expect(chip.locator('.swatch')).toHaveCSS('background-color', 'rgb(18, 52, 86)');
  await expect(regular).toHaveCSS('background-image', /18, 52, 86/);
});

test('ночная смена сохраняет исходные границы при отказе правки и удаления', async ({ page }) => {
  const { manual } = await grid(page);
  await manual.click();
  await expect(page.locator('#cell-sh-from')).toHaveValue('21:15');
  await expect(page.locator('#cell-sh-until')).toHaveValue('06:45');
  await expect(page.locator('#cell-sh-next')).toBeChecked();
  const url = '**/api/schedule/shift';
  await page.route(url, r => fail(r, 'Ошибка правки'));
  await page.route(url + '?*', r => fail(r, 'Ошибка удаления'));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#cell-sh-save')]);
  expect(req.postDataJSON().shifts).toEqual([{ start: '21:15', end: '06:45', end_next_day: true }]);
  await toast(page, 'Ошибка правки');
  await click(page, '#cell-sh-drop');
  await toast(page, 'Ошибка удаления');
  await expect(page.locator('#cell-sh-next')).toBeChecked();
});

test('отсутствие на всю ночную смену передаёт переход на следующий день', async ({ page }) => {
  const { manual, id, date } = await grid(page);
  const url = '**/api/schedule/absence';
  await page.route(url, r => fail(r, 'Пересечение отсутствий'));
  await page.route('**/api/schedule/timeoff-hours?*', r => fail(r, 'Нет часов'));
  await Promise.all([page.waitForResponse('**/api/schedule/timeoff-hours?*'), manual.click()]);
  await expect(page.locator('#cell-abs-hours')).toBeEmpty();
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#cell-abs-shift')]);
  expect(req.postDataJSON()).toMatchObject({ employee_id: id, date, from_time: '21:15', until_time: '06:45', next_day: true });
  await toast(page, 'Пересечение отсутствий');
  await expect(page.locator('#cell-abs-next')).toBeChecked();
});

test('PDF и удаление относятся к выбранному интервалу', async ({ page }) => {
  const { manual } = await grid(page);
  await manual.click();
  const url = '**/api/schedule/absence-period?*';
  await page.route(url, r => fail(r, 'Нет заявления'));
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-abs-pdf="602"]')]);
  expect(new URL(req.url()).searchParams.get('absence_id')).toBe('602');
  await toast(page, 'Нет заявления');
  await page.route('**/api/schedule/absence/601', r => fail(r, 'Нельзя удалить'));
  await click(page, '[data-abs-del="601"]');
  await toast(page, 'Нельзя удалить');
  await expect(page.locator('[data-abs-del]')).toHaveCount(2);
});

test('без смены нельзя назначить отсутствие на всю смену', async ({ page }) => {
  const { free } = await grid(page);
  await free.click();
  await expect(page.locator('#modal #cell-tabel')).toBeVisible();
  await expect(page.locator('#cell-abs-shift')).toHaveCount(0);
});

test('выгрузки графика запрашивают открытый месяц', async ({ page }) => {
  await open(page, 'schedule');
  await expect(page.locator('#grid-host table')).toBeVisible();
  const [month] = await Promise.all([page.waitForRequest('**/api/schedule?*'), click(page, '#m-next')]);
  for (const fmt of ['pdf', 'xlsx']) {
    const url = '**/api/schedule/' + fmt + '?*';
    await page.route(url, r => fail(r, 'Ошибка ' + fmt));
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#btn-' + fmt)]);
    expect(new URL(req.url()).search).toBe(new URL(month.url()).search);
    await toast(page, 'Ошибка ' + fmt);
  }
});
