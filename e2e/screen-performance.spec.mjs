/* Ручной замер на демоданных. Обычный прогон не зависит от времени отклика. */
import { expect, test } from './fixtures.mjs';
import { login, watchErrors } from './helpers.mjs';

const screens = [
  ['stays', '#view-stays.active .sb-grid [data-unit-row]', '/api/stays/board/units'],
  ['guests', '#view-guests.active [data-gl-row]', '/api/stays/guests/list'],
  ['today', '#view-today.active [data-today-ready="board"]', '/api/presence/board'],
  ['schedule', '#view-schedule.on .sched .emp-row', '/api/schedule'],
  ['#m-next', '#view-schedule.on .sched .emp-row', '/api/schedule'],
  ['#m-prev', '#view-schedule.on .sched .emp-row', '/api/schedule'],
  ['timesheet', '#view-timesheet.on .v4-grid tbody tr', '/api/tabel'],
  ['night', '#view-night.active .night-zone', '/api/night/today'],
];

async function measure([view, selector, endpoint]) {
  performance.clearResourceTimings();
  const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
  const resources = () => performance.getEntriesByType('resource').filter(r => new URL(r.name).pathname.startsWith('/api/'));
  const start = performance.now();
  if (view.startsWith('#')) document.querySelector(view).click();
  else window.navigate(view);
  // Старый результат на экране сам по себе ещё не доказывает готовность нового.
  do {
    await frame();
    if (performance.now() - start > 15000) throw new Error('Экран не открылся: ' + view);
  } while (!resources().some(r => new URL(r.name).pathname === endpoint) ||
    !document.querySelector(selector)?.getClientRects().length);
  await frame();
  const total = performance.now() - start;
  const requests = resources();
  return {
    view, total, rows: document.querySelectorAll(selector).length,
    paths: requests.map(r => new URL(r.name).pathname).sort(),
    delay: requests.find(r => new URL(r.name).pathname === endpoint).startTime - start,
  };
}

if (process.env.SCREEN_PERF === '1') {
  test.use({ serviceWorkers: 'block', trace: 'off',
    baseURL: 'http://127.0.0.1:' + (Number(process.env.E2E_PORT || 8180) + 2) });
  test('время открытия экранов на демобазе с ночной сменой', async ({ browser, page }) => {
    test.setTimeout(180000);
    const errors = watchErrors(page);
    await login(page, 'admin');
    await page.locator('[data-today-ready="board"]').waitFor();
    expect(await page.evaluate(() => !!window.__butlerCoverage)).toBe(false);
    console.log('Chromium', browser.version(), page.viewportSize(), await page.evaluate(() => [state.year, state.month]));
    const samples = [];
    for (let round = 0; round <= 11; round++) {
      for (const screen of screens) {
        const sample = await page.evaluate(measure, screen);
        if (round) samples.push(sample);
      }
    }
    for (const [view] of screens) {
      const group = samples.filter(s => s.view === view);
      const times = key => group.map(s => s[key]).sort((a, b) => a - b).map(t => +t.toFixed(1));
      console.log(JSON.stringify({ view, rows: [...new Set(group.map(s => s.rows))],
        paths: [...new Set(group.map(s => s.paths.join(' ')))], delay: times('delay'), total: times('total') }));
    }
    expect(errors).toEqual([]);
  });
}
