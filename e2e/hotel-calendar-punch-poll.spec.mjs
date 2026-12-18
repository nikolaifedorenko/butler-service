import { expect, test } from './fixtures.mjs';
import { apiLogin } from './helpers.mjs';

test.use({ serviceWorkers: 'block', timezoneId: 'America/Los_Angeles' });

const HOTEL_NOW = '2026-12-01T04:00:00';
const INSTANT = new Date(HOTEL_NOW + '+03:00');
const status = { today: '2026-12-01', now: HOTEL_NOW, on_shift: false };

test('График и календарь правил открываются на месяце отеля', async ({ page }) => {
  const loginResult = await apiLogin(page.request, 'admin');
  expect(loginResult.ok()).toBe(true);
  await page.clock.setFixedTime(INSTANT);
  const release = Promise.withResolvers();
  await page.route('**/api/health', async route => {
    await release.promise;
    await route.fulfill({ json: { ok: true, tz: 'Europe/Moscow', server_time_local: HOTEL_NOW } });
  });
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), server_time_local: HOTEL_NOW } });
  });
  try {
    await page.goto('/');
    await expect(page.locator('#view-today.active')).toBeVisible();
    await page.evaluate(() => window.navigate('schedule'));
    await expect(page.locator('#view-schedule #m-label')).toHaveText('декабрь 2026');

    await page.locator('#m-next').click();
    await expect(page.locator('#m-label')).toHaveText('январь 2027');
    await page.locator('#m-today').click();
    await expect(page.locator('#m-label')).toHaveText('декабрь 2026');

    await page.evaluate(() => window.navigate('settings'));
    await page.locator('#st-nav [data-st="calendar"]').click();
    await expect(page.locator('#view-settings #cl-label')).toHaveText('декабрь 2026');
  } finally {
    release.resolve();
  }
});

test('история личных отметок использует месяц, дату и время отеля', async ({ page }) => {
  expect((await apiLogin(page.request, 'ivanov')).ok()).toBe(true);
  await page.clock.setFixedTime(INSTANT);
  await page.route('**/api/punches/status', route => route.fulfill({ json: status }));
  const historyRequest = page.waitForRequest('**/api/punches?**');
  await page.route('**/api/punches?**', route => route.fulfill({
    json: [{ id: 123, kind: 'IN', ts: '2026-12-01T00:15:00', source: 'self' }],
  }));
  await page.goto('/');
  await page.locator('#view-today.active').waitFor();
  await page.evaluate(() => window.navigate('me'));

  const query = new URL((await historyRequest).url()).searchParams;
  expect(query.get('year')).toBe('2026');
  expect(query.get('month')).toBe('12');
  const view = page.locator('#view-me');
  await expect(view.locator('.me-date')).toHaveText('вторник, 1 декабря 2026 · 04:00');
  await expect(view.locator('#me-history .history-item')).toContainText('1 декабря');
  await expect(view.locator('#me-history .history-item .t')).toHaveText('00:15');
});

test('запоздавший опрос личных отметок не откатывает сохранённый приход', async ({ page }) => {
  expect((await apiLogin(page.request, 'ivanov')).ok()).toBe(true);
  await page.clock.install({ time: INSTANT });
  let hold = false;
  const arrived = Promise.withResolvers(), release = Promise.withResolvers();
  await page.route('**/api/punches/status', async route => {
    if (hold) {
      hold = false;
      arrived.resolve();
      await release.promise;
    }
    await route.fulfill({ json: status });
  });
  await page.route('**/api/punches', route => route.fulfill({
    json: {
      message: 'Отметка принята',
      status: { ...status, on_shift: true, session_start: HOTEL_NOW },
      punch: { kind: 'IN' },
    },
  }));

  await page.goto('/');
  await page.locator('#view-today.active').waitFor();
  await page.evaluate(() => window.navigate('me'));
  const button = page.locator('#view-me #punch-btn');
  await expect(button).toContainText('Пришёл на работу');
  hold = true;
  await page.clock.fastForward(31_000);
  await arrived.promise;
  const oldStatus = page.waitForResponse('**/api/punches/status');
  try {
    await button.click();
    await expect(button).toContainText('Ушёл с работы');
  } finally {
    release.resolve();
  }
  await (await oldStatus).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(button).toContainText('Ушёл с работы');
});
