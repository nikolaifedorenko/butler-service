import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('до открытия ночной смены доступны архив и обновление без кнопок действующего отчёта', async ({ page }) => {
  await login(page, 'admin');
  const url = '**/api/night/today';
  await page.route(url, route => route.fulfill({ json: { available: false, note: 'Ожидается открытие смены' } }));
  await page.route(url, route => route.fulfill({ json: { available: false, note: '' } }), { times: 1 });
  await page.evaluate(() => window.navigate('night'));
  const body = page.locator('#night-body');
  await expect(body).toContainText('Отчёта пока нет');
  await expect(body).toContainText('Ночная смена ещё не началась');
  await expect(page.locator('#night-close')).toBeHidden();
  await expect(page.locator('#night-pdf')).toBeHidden();
  await expect(page.locator('#night-archive')).toBeVisible();
  await page.locator('#night-refresh').click();
  await expect(body).toContainText('Ожидается открытие смены');
});

test('До начала учёта видна дата первой смены и доступен архив', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/night/today', route => route.fulfill({
    json: { available: false, note: 'Первая смена начнётся 01.01.2027 в 20:00' },
  }));
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-body')).toContainText('01.01.2027');
  await expect(page.locator('#night-archive')).toBeVisible();
  await expect(page.locator('#night-close')).toBeHidden();
});
