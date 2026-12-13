import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, tab, toast } from './visits.mjs';

const hold = { id: 131, unit_id: 8131, unit: 'Архивный объект', version: 1, start: '2026-11-05', end: '2026-11-07',
  start_half: 'AM', end_half: 'PM', reason: '', created_at: '2026-11-04T10:00:00' };
const booking = { id: 132, check_in: hold.start, check_out: hold.end, nights: 2, early: true, late: true,
  created_at: hold.created_at, main_guest: 'Орлов' };
const books = '**/api/stays/bookings?*';
const ooo = '**/api/stays/ooo?*';
const response = (route, row, total = 1) => route.fulfill({ json: { rows: [row], total } });
const query = async (page, url, fn) => {
  const [res] = await Promise.all([page.waitForResponse(url), fn()]);
  await res.finished();
  return Object.fromEntries(new URL(res.url()).searchParams);
};
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

test.beforeEach(async ({ page }) => { await prepare(page); });

test('повторное продление не дублирует запрос, уход со страницы освобождает правку', async ({ page }) => {
  const url = '**/api/stays/reservations/132/edit-lease';
  const requests = [];
  await page.route(url, r => {
    const method = r.request().method();
    requests.push(method);
    return method === 'PUT' ? fail(r, 'Нет связи', 503) : r.fulfill({ json: { token: 'demo' } });
  });
  await page.evaluate(async () => {
    const { acquireReservationEditLease } = await import('/static/js/modules/stays_edit_lease.js');
    const lease = await acquireReservationEditLease(132);
    window.conflicts = [];
    lease.mount(text => window.conflicts.push(text));
  });
  for (let i = 0; i < 2; i++) {
    await query(page, url, () => page.evaluate(() => {
      document.dispatchEvent(new Event('visibilitychange'));
      document.dispatchEvent(new Event('visibilitychange'));
    }));
    await settle(page);
  }
  await query(page, url, () => page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide'))));
  expect(requests).toEqual(['POST', 'PUT', 'PUT', 'DELETE']);
  expect(await page.evaluate(() => window.conflicts)).toEqual([]);
});

test('список броней ограничивает диапазон, показывает время и фильтрует сопровождение', async ({ page }) => {
  await page.route(books, r => response(r, booking));
  await page.route('**/api/stays/fund', async r => {
    const data = await (await r.fetch()).json();
    await r.fulfill({ json: { ...data, labels: [] } });
  });
  await open(page);
  await tab(page, 'bookings');
  const row = page.locator('[data-bk-row="132"]');
  for (const label of ['#132', 'РЗ', 'ПВ']) await expect(row).toContainText(label);
  await click(page, '[data-bk-dd=label] summary');
  await expect(page.locator('[data-bk-dd=label]')).toContainText('нет');
  await click(page, '[data-bk-dd=label] summary');
  for (const dir of ['desc', 'asc']) {
    expect(await query(page, books, () => click(page, '[data-bk-sort=check_in]'))).toMatchObject({ dir });
  }
  const period = mode => query(page, books, () => page.locator('#bk-period').selectOption(mode));
  await period('custom');
  const first = page.locator('#bk-first'), last = page.locator('#bk-last');
  await first.clear();
  await last.clear();
  expect(await query(page, books, () => first.fill('2020-01-01'))).toMatchObject({ last: '2020-12-31' });
  await query(page, books, () => last.fill('2019-12-31'));
  await toast(page, 'Конец периода раньше начала');
  await period('month');
  expect(await period('custom')).toMatchObject({ first: '2020-01-01', last: '2020-01-01' });
  if (!await page.locator('#sf-esc').isVisible()) await click(page, '.sf-toggle');
  expect(await query(page, books, () => click(page, '#sf-esc'))).toMatchObject({ escorted: '1' });
  await page.route('**/api/stays/reservations/132/card', r => fail(r, 'Нет брони'));
  await row.press('ArrowRight');
  await expect(page.locator('#modal')).toBeHidden();
  await row.press('Space');
  await toast(page, 'Нет брони');
});

test('все даты OOO и сортировка, архивный объект сохраняется при отказе удаления', async ({ page }) => {
  await page.route(ooo, r => response(r, hold));
  await open(page);
  await tab(page, 'ooo');
  await expect(page.locator('#oo-total')).toBeVisible();
  const params = await query(page, ooo, () => page.locator('#pd-mode').selectOption('all'));
  expect(params).not.toHaveProperty('first');
  expect(params).not.toHaveProperty('last');
  for (const dir of ['desc', 'asc']) {
    const sort = '[data-oo-sort=start]';
    expect(await query(page, ooo, () => click(page, sort))).toMatchObject({ dir });
    await expect(page.locator(sort)).toContainText(dir === 'asc' ? '↑' : '↓');
  }
  const row = page.locator('[data-oo-row="131"]');
  await expect(row.locator('td').nth(4)).toHaveText('—');
  await row.press('ArrowLeft');
  await expect(page.locator('#hf-title')).toHaveCount(0);
  await row.press('Space');
  await expect(page.locator('#hf-unit option:checked')).toHaveText('Архивный объект');
  await page.route('**/api/stays/ooo/131?*', r => r.fulfill({ json: { diff: {}, overbook_refused: 'Запрещён овербукинг' } }));
  await click(page, '#hf-delete');
  await expect(page.locator('#rf-preview-out')).toContainText('Запрещён овербукинг');
  await expect(page.locator('#modal [data-save]')).toBeDisabled();
  const delayed = Promise.withResolvers();
  const url = '**/api/stays/ooo/131?*';
  await page.route(url, async r => { await delayed.promise; await fail(r, 'Ошибка старой формы'); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#hf-delete')]);
  try { await page.keyboard.press('Escape'); } finally { delayed.resolve(); }
  await (await req.response()).finished();
  await settle(page);
  await expect(page.locator('#toast-host')).not.toContainText('Ошибка старой формы');
  await page.evaluate(async data => {
    const { openOooForm } = await import('/static/js/modules/stays_ooo.js');
    await openOooForm(data);
  }, { ...hold, unit: null });
  await expect(page.locator('#hf-unit option:checked')).toHaveText('№8131');
});

test('просмотр OOO без права правки не открывает редактор', async ({ page }) => {
  await page.route(ooo, r => response(r, hold));
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(key => key !== 'stays.edit'); });
  await open(page);
  await tab(page, 'ooo');
  await click(page, '[data-oo-row="131"]');
  await expect(page.locator('#oo-new, #hf-title')).toHaveCount(0);
});

for (const [view, url, row, prefix, action] of [
  ['ooo', ooo, hold, 'oo', '#pd-mode'], ['bookings', books, booking, 'bk', '#bk-unassigned'],
]) {
  for (const more of [false, true]) {
    test('поздний ответ не меняет новый период — ' + view + (more ? ' догрузка' : ' первая страница'), async ({ page }) => {
      await page.route(url, r => response(r, row, 2));
      await open(page);
      await tab(page, view);
      const total = page.locator('#' + prefix + '-total');
      await expect(total).toContainText('2');
      const change = () => view === 'ooo'
        ? page.locator(action).selectOption({ index: 2 }) : click(page, action);
      const reset = () => view === 'ooo'
        ? page.locator(action).selectOption('month') : click(page, action);
      for (const error of [true, false]) {
        const gate = Promise.withResolvers();
        await page.route(url, async r => {
          await gate.promise;
          return error ? fail(r, 'Устаревший ответ') : response(r, row, 77);
        }, { times: 1 });
        const [delayed] = await Promise.all([page.waitForRequest(url), more ? click(page, '#' + prefix + '-more') : change()]);
        try {
          await query(page, url, more ? change : reset);
        } finally { gate.resolve(); }
        await (await delayed.response()).finished();
        await settle(page);
        await expect(total).toContainText('2');
        await expect(total).not.toContainText('77');
        await expect(page.locator('#toast-host')).not.toContainText('Устаревший ответ');
        if (more) await query(page, url, reset);
      }
    });
  }
}
