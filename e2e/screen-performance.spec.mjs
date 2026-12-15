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

  test('время появления вариантов второго родителя у батлера', async ({ browser, page }) => {
    const errors = watchErrors(page);
    await login(page, 'ivanov');
    await page.locator('[data-today-ready="mine"]').waitFor();
    expect(await page.evaluate(() => !!window.__butlerCoverage || window.state.perms.includes('stays.edit'))).toBe(false);
    const people = Array.from({ length: 7 }, (_, i) => ({
      id: i + 1, name: 'Гость ' + i, editable: true, can_open_card: true,
    }));
    const links = people.slice(1).map(({ id }) => ({ a: 1, b: id, id, kind: 'partner', editable: true, former: false }));
    await page.route('**/api/stays/guests/1/family', r => r.fulfill({ json: { people, links, parents: [], kin: [] } }));
    let requests = 0;
    await page.route(/\/api\/stays\/guests\/\d+$/, r => {
      requests++;
      return r.fulfill({ json: people.find(p => r.request().url().endsWith('/' + p.id)) });
    });
    await page.evaluate(async () => {
      const { renderFamilyTree } = await import('/static/js/modules/stays_family.js');
      const host = document.createElement('div');
      host.className = 'ft';
      document.querySelector('#view-today').prepend(host);
      await renderFamilyTree(host, 1, { editable: true });
    });
    const times = [], counts = [];
    for (let i = 0; i <= 11; i++) {
      requests = 0;
      const total = await page.evaluate(async () => {
        const start = performance.now();
        document.querySelector('[data-ft-add=child]').click();
        document.querySelector('[data-ft-child-mode=new]').click();
        const ready = () => document.querySelectorAll('[data-ft-second-pick]:enabled').length === 6 &&
          document.querySelector('[data-ft-second-pick]').getClientRects().length;
        if (!ready()) await new Promise(resolve => new MutationObserver((_, observer) => {
          if (!ready()) return;
          observer.disconnect();
          resolve();
        }).observe(document.querySelector('.ft'), { childList: true, subtree: true }));
        const end = performance.now();
        document.querySelector('[data-ft-cancel]').click();
        return end - start;
      });
      if (i) { times.push(+total.toFixed(1)); counts.push(requests); }
    }
    console.log('Chromium', browser.version(), JSON.stringify({ total: times.sort((a, b) => a - b), counts }));
    expect(errors).toEqual([]);
  });
}
