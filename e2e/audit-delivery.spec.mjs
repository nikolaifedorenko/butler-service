import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const today = '**/api/night/today';
const journal = '**/api/night/reports/37/defects';
const repeat = '**/api/notify/dispatches/482/resend';
const retry = '[data-retry="482"]';
const failed = { id: 482, status: 'failed', status_title: 'ошибка', error: 'Чат недоступен',
  can_retry: true, target: '-490', message: 'Свет в холле', channel_title: 'чат Telegram', attempts: 1 };

async function show(page, row = failed, user = 'admin') {
  await login(page, user);
  await page.route('**/api/notify/**', r => r.abort());
  await page.route('**/api/night/**', r => r.abort());
  const item = { id: 51, text: 'Свет', answer: 'bad', dispatched_at: null };
  const report = { id: 37, date: '2026-10-20', deadline: '2026-10-21T08:00:00+03:00',
    readonly: false, zones: [], areas: [{ id: 17, name: 'Холл', items: [item] }] };
  await page.route(today, r => r.fulfill({ json: { available: true, report } }));
  await page.route(journal, r => r.fulfill({ json: { report, groups: [], dispatches: [row] } }));
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-defects')).toHaveText('Недостатки · 1');
  await page.locator('#night-defects').click();
  await expect(page.locator('[data-msg="482"]')).toBeVisible();
  return { item, report };
}

test('журнал смены не предлагает недоступные сотруднику повтор и выгрузку', async ({ page }) => {
  await show(page, failed, 'ivanov');
  await expect(page.locator(retry)).toHaveCount(0);
  await expect(page.locator('#df-csv')).toHaveCount(0);
  await page.locator('[data-msg="482"]').click();
  await expect(page.locator('#modal pre')).toHaveText(failed.message);
});

test('неизвестный итог виден вместе с предупреждением до нажатия повтора', async ({ page }) => {
  const error = 'Статус доставки неизвестен. Проверьте у получателя, прежде чем повторять';
  await show(page, { ...failed, status_title: 'итог неизвестен', error });
  await expect(page.locator('#modal tbody')).toContainText('итог неизвестен');
  await expect(page.locator('#modal tbody')).toContainText(error);
  await expect(page.locator(retry)).toBeEnabled();
  await page.route('**/api/notify/dispatches/export.csv?domain=night',
    r => r.fulfill({ contentType: 'text/csv', body: 'Статус\nитог неизвестен' }));
  const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#df-csv').click()]);
  expect(download.suggestedFilename()).toBe('otpravki-2026-10-20.csv');
});

test('успешный повтор обновляет журнал и число замечаний на экране смены', async ({ page }) => {
  const failedRow = { ...failed };
  const { item } = await show(page, failedRow);
  await page.route(repeat, r => {
    item.dispatched_at = '2026-10-21T01:25:00+03:00';
    Object.assign(failedRow, { status: 'sent', status_title: 'отправлено', attempts: 2, can_retry: false, error: '' });
    return r.fulfill({ json: { dispatch: failedRow } });
  });
  await page.locator(retry).click();
  await expect(page.locator('#modal tbody')).toContainText('отправлено (попыток: 2)');
  await page.keyboard.press('Escape');
  await expect(page.locator('#night-defects')).toHaveText('Недостатки');
});

test('пока идёт повтор, второй запрос заблокирован, а закрытый журнал не открывается снова', async ({ page }) => {
  await show(page);
  const gate = Promise.withResolvers();
  let calls = 0;
  await page.route(repeat, async r => {
    calls++;
    await gate.promise;
    await r.fulfill({ json: { dispatch: { ...failed, error: 'Вложение недоступно', status_title: 'частично отправлено' } } });
  });
  const button = page.locator(retry);
  try {
    await Promise.all([page.waitForRequest(repeat), button.click()]);
    await expect(button).toBeDisabled();
    await button.evaluate(b => b.click());
    await page.keyboard.press('Escape');
  } finally { gate.resolve(); }
  await expect(page.locator('#toast-host')).toContainText('Вложение недоступно');
  await expect(page.locator('#modal-backdrop')).toBeHidden();
  expect(calls).toBe(1);
});

test('после отказа повтора журнал показывает неопределённость и последнюю причину', async ({ page }) => {
  const row = { ...failed, status_title: 'итог неизвестен', error: 'Нет подтверждения' };
  await show(page, row);
  await page.route(repeat, route => {
    row.error = 'Статус доставки неизвестен. Проверьте у получателя, прежде чем повторять. Последний повтор: Чат недоступен';
    row.attempts++;
    return route.fulfill({ json: { dispatch: row } });
  });
  await page.locator(retry).click();
  const journalRow = page.locator('#modal tbody');
  await expect(journalRow).toContainText('Последний повтор: Чат недоступен');
  await expect(journalRow).toContainText('итог неизвестен');
  await expect(journalRow).toContainText('Проверьте у получателя');
  await expect(page.locator(retry)).toBeEnabled();
});
