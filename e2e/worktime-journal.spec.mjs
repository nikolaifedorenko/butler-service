import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.beforeEach(async ({ page }) => prepare(page));
const entry = { id: 771, employee: 'Иванов', source: 'manual', kind: 'IN', ts: '2025-02-03T08:00:00' };
const punches = '**/api/punches?*';

for (const error of [false, true]) {
  test('смена месяца сохраняет новые строки, когда поздно приходит ' + (error ? 'ошибка' : 'ответ'), async ({ page }) => {
    const gate = Promise.withResolvers();
    const late = '**/api/punches?year=2025&month=1';
    await page.route(punches, r => r.fulfill({ json: [entry] }));
    await open(page, 'marks');
    await expect(page.locator('#pj-body')).toContainText('Иванов');
    await page.route(late, async r => {
      await gate.promise;
      return error ? fail(r, 'Ошибка января') : r.fulfill({ json: [] });
    });
    const month = page.locator('#pj-month');
    try {
      await Promise.all([page.waitForRequest(late), month.fill('2025-01')]);
      await expect(page.locator('#pj-body [data-pj-del]')).toHaveCount(0);
      await page.route('**/api/punches?year=2025&month=2', r => r.fulfill({ json: [{ ...entry, note: 'Февраль' }] }));
      await month.fill('2025-02');
      await expect(page.locator('#pj-body')).toContainText('Февраль');
    } finally {
      const response = page.waitForResponse(late);
      gate.resolve();
      await (await response).finished();
    }
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('#pj-body')).toContainText('Февраль');
  });
}

test('сбой доски не мешает повторить загрузку и отменить выбранную отметку', async ({ page }) => {
  await page.route('**/api/presence/board', r => fail(r, 'Ошибка доски'), { times: 1 });
  let rows = [entry];
  await page.route(punches, r => r.fulfill({ json: rows }));
  await page.route('**/api/punches/771', r => {
    rows = [];
    return r.fulfill({ json: { warning: 'Проверьте смену' } });
  });
  await open(page, 'marks');
  await expect(page.locator('#mk-body')).toContainText('Ошибка доски');
  await click(page, '#mk-refresh');
  await expect(page.locator('#mk-body .stat')).toHaveCount(3);
  await click(page, '[data-pj-del="771"]');
  await expect(page.locator('#modal')).toContainText('Иванов');
  await click(page, '[data-no]');
  await click(page, '[data-pj-del="771"]');
  const [req] = await Promise.all([
    page.waitForRequest('**/api/punches/771'),
    page.waitForRequest('**/api/presence/board'),
    click(page, '[data-yes]'),
  ]);
  expect(req.method()).toBe('DELETE');
  await toast(page, 'Отметка отменена');
  await expect(page.locator('#pj-body')).toContainText('Отметок за месяц нет');
});

test('ошибка журнала и незаполненная пара отметок', async ({ page }) => {
  await page.route(punches, r => fail(r, 'Ошибка журнала'));
  await open(page, 'marks');
  await expect(page.locator('#pj-body')).toContainText('Ошибка журнала');
  await click(page, '#pj-add');
  await page.locator('#pf-kind').selectOption({ label: 'Пришёл и ушёл' });
  await page.locator('#pf-ts').fill('2025-02-03T08:00');
  await click(page, '#modal [data-save]');
  await expect(page.locator('#pf-end')).toBeFocused();
  await page.locator('#pf-end').fill('2025-02-03T19:00');
  const url = '**/api/punches/backfill-session';
  await page.route(url, r => r.fulfill({ json: { message: 'Пара сохранена', warnings: [] } }));
  await page.route(url, r => fail(r, 'Смена уже закрыта'), { times: 1 });
  await click(page, '#modal [data-save]');
  await toast(page, 'Смена уже закрыта');
  await expect(page.locator('#pf-end')).toHaveValue('2025-02-03T19:00');
  await page.route(punches, r => r.fulfill({ json: [entry] }));
  await page.route('**/api/presence/board', async r => {
    const data = await (await r.fetch()).json();
    data.yet_to_come = [{ employee: { short_name: 'Смирнов' }, expected_at_hm: '09:00', already_started: true }];
    await r.fulfill({ json: data });
  });
  await click(page, '#modal [data-save]');
  await expect(page.locator('#pj-body')).toContainText('Иванов');
  await expect(page.locator('#mk-body .presence-card.late').filter({ hasText: 'Смирнов' })).toBeVisible();
});
