import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { click, open } from './visits.mjs';

test.use({ serviceWorkers: 'block' });

for (const [tab, selector] of [['blocks', '#bl-q'], ['ooo', '#oo-q']]) {
  test('поиск не восстанавливает прежний фильтр после сброса — ' + tab, async ({ page }) => {
    await login(page, 'admin');
    await open(page);
    await click(page, '[data-stab="' + tab + '"]');
    await expect(page.locator(selector)).toBeVisible();
    await page.clock.install();
    await page.locator(selector).fill('Прежнее значение');
    await page.evaluate(async () => (await import('/static/js/app.js')).resetUserViewState());
    await page.clock.fastForward(500);
    const search = await page.evaluate(async () => {
      const { staysBlock } = await import('/static/js/modules/stays_blocks.js');
      const { staysOoo } = await import('/static/js/modules/stays_ooo.js');
      return [staysBlock.q, staysOoo.q];
    });
    expect(search).toEqual(['', '']);
  });
}

for (const [mode, selector] of [['бронь', '#rf-guest-q'], ['связь', '#gc-link-q']]) {
  test('закрытая форма не запрашивает гостей по отложенному вводу — ' + mode, async ({ page }) => {
    await login(page, 'admin');
    const guest = { id: 729, last_name: 'Леснов', editable: true, fields: {}, preferences: {},
      links: [], stays: [], special_dates: [] };
    await page.route('**/api/stays/guests/729/card', r => r.fulfill({ json: guest }));
    await page.route('**/api/stays/guests/729/prefs', r => r.fulfill({ json: [] }));
    await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [] }));
    await page.evaluate(async mode => {
      const { openGuestCard, openReservationForm } = await import('/static/js/modules/stays_forms.js');
      if (mode === 'бронь') await openReservationForm(null);
      else await openGuestCard(729, undefined, { fromFamily: true });
    }, mode);
    await expect(page.locator(selector)).toBeVisible();
    await page.clock.install();
    const requests = [];
    page.on('request', req => {
      const url = new URL(req.url());
      if (url.pathname === '/api/stays/guests') requests.push(url.searchParams.get('q'));
    });
    await page.locator(selector).fill('Прежний запрос');
    await page.keyboard.press('Escape');
    await expect(page.locator(selector)).toHaveCount(0);
    await page.clock.fastForward(500);
    // Дожидаемся следующего запроса страницы, чтобы учесть события сети из таймера.
    await page.evaluate(async () => (await fetch('/api/health')).text());
    expect(requests).toEqual([]);
  });
}
