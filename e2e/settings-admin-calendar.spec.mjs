import { expect, test } from './fixtures.mjs';
import { click, fail, open, toast, prepareAdmin } from './settings-admin.mjs';

test.beforeEach(prepareAdmin);

const modifiers = '**/api/engine-settings/modifiers?*';
const holidays = '**/api/doublepay?year=*';
const start = async page => {
  await page.evaluate(async () => {
    const { settingsUI } = await import('/static/js/modules/settings.js');
    Object.assign(settingsUI, { calYear: 2027, calMonth: 1, calDay: null });
  });
  await open(page, 'calendar');
};

test('календарь показывает обе части переходящего через Новый год ВИП-периода', async ({ page }) => {
  await page.route(holidays, r => r.fulfill({ json: { days: [], scopes: [], vip: [
    { start_date: '2026-12-30', end_date: '2027-01-02', employee_name: 'Иванов', note: 'Вилла', days: 4 },
  ] } }));
  await page.route(modifiers, r => r.fulfill({ json: [
    { period_start: '2027-01-01', title: 'Период', name: 'plan_equals_fact', value: 'yes', employee_id: 99999 },
    { date: '2027-01-02', title: 'На день', name: 'plan_equals_fact', value: 'no' },
  ] }));
  await start(page);
  await click(page, '[data-day="2027-01-02"]');
  const panel = page.locator('#cl-day');
  await expect(panel).toContainText('ВИП: Иванов · Вилла');
  await expect(panel).toContainText('На день');
  await expect(panel).toContainText('Период · сотрудник #99999');
  await click(page, '[data-day="2027-01-03"]');
  await expect(panel).not.toContainText('ВИП: Иванов');
  await click(page, '#cl-prev');
  await click(page, '[data-day="2026-12-31"]');
  await expect(panel).toContainText('ВИП: Иванов');
  await click(page, '#cl-next');
  await expect(panel).toContainText('День не выбран');
});

test('правило и проверитель открываются на выбранный день, пустая дата не отправляется', async ({ page }) => {
  await start(page);
  const day = '2027-01-23';
  await click(page, '[data-day="' + day + '"]');
  await click(page, '[data-day-rule]');
  await expect(page.locator('#wz-date')).toHaveValue(day);
  await expect(page.locator('#wz-when')).toHaveValue('day');
  let writes = 0;
  await page.route('**/api/engine-settings/modifiers', r => {
    writes++;
    return fail(r, 'Ошибка записи');
  });
  await page.locator('#wz-date').clear();
  await click(page, '#modal [data-save]');
  await toast(page, 'Укажите дату');
  expect(writes).toBe(0);
  await click(page, '#modal [data-cancel]');
  await click(page, '[data-day-check]');
  await expect(page.locator('#rs-date')).toHaveValue(day);
  await click(page, '#modal [data-close]');
  await click(page, '#cl-add');
  await expect(page.locator('#wz-when')).toHaveValue('period');
  await click(page, '#modal [data-cancel]');
  await click(page, '[data-day-tabel]');
  await expect(page.locator('#view-grafik.active')).toBeVisible();
});

test('сбой источников календаря не выглядит как отсутствие правил', async ({ page }) => {
  await page.route(modifiers, r => fail(r, 'Ошибка правил'));
  await page.route(holidays, r => fail(r, 'Ошибка дней'));
  await start(page);
  await click(page, '[data-day="2027-01-23"]');
  await expect(page.locator('#cl-day')).not.toContainText('отдельных правил нет');
  await expect(page.locator('#st-body')).toContainText('Ошибка правил');
  await expect(page.locator('#st-body')).toContainText('Ошибка дней');
  await page.route(modifiers, r => r.fulfill({ json: [] }));
  await page.route(holidays, r => r.fulfill({ json: { days: [], scopes: [], vip: [] } }));
  await page.getByRole('alert').filter({ hasText: 'Календарь загружен частично' }).getByRole('button', { name: 'Повторить' }).click();
  await expect(page.locator('#cl-day')).toContainText('отдельных правил нет');
});

test('предпросмотр полумесяца совпадает с первой датой периода не раньше указанной', async ({ page }) => {
  const dates = ['2028-02-01', '2028-02-02', '2028-02-15', '2028-02-16', '2028-02-29', '2028-12-31'];
  const actual = await page.evaluate(async values => {
    const { settingsAppliesFrom } = await import('/static/js/modules/settings.js');
    return values.map(value => settingsAppliesFrom(value, 'half_month'));
  }, dates);
  expect(actual).toEqual(['2028-02-01', '2028-02-16', '2028-02-16', '2028-02-16', '2028-03-01', '2029-01-01']);
});
