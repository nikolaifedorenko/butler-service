import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

const statusUrl = '**/api/punches/status';
const mineUrl = '**/api/stays/mine/today';
const boardUrl = '**/api/presence/board';
const date = '2026-12-05';
const shift = { start_hm: '09:00', end_hm: '19:00' };
const reservation = { check_in: date, check_out: '2026-12-08', guests: [], reservation_id: 813, logistics: [{ description: 'Встреча' }] };
async function refresh(page) {
  // Карточки появляются по одной. Опрос подписывается лишь после ответа последнего блока.
  await page.waitForFunction(() => window.state.timers.length > 0);
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
}
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

test('время отеля задаёт приветствие, запрет прихода и ухода скрывает кнопку', async ({ page }) => {
  await prepare(page, 'ivanov');
  let status;
  await page.route(statusUrl, r => r.fulfill({ json: status }));
  for (const [hour, greeting, extra, text] of [
    ['03', 'Доброй ночи', { shift }, 'Отметка сейчас недоступна'],
    ['08', 'Доброе утро', { shift, punch_status_hint: 'Отпуск' }, 'Отпуск'],
    ['14', 'Добрый день', {}, 'отметка недоступна'],
    ['18', 'Добрый вечер', { punch_status_hint: 'Выходной' }, 'Выходной'],
    ['21', 'Добрый вечер', { on_shift: true, punch_out_allowed: false, session_start: date + 'T09:00:00' }, 'На смене с 09:00'],
  ]) {
    status = { on_shift: false, punch_in_allowed: false, now: date + 'T' + hour + ':15:00', ...extra };
    const [response] = await Promise.all([page.waitForResponse(statusUrl), open(page, 'today')]);
    await response.finished();
    await expect(page.locator('.today-hello')).toContainText(greeting);
    await expect(page.locator('#view-today .today-shift')).toContainText(text);
    await expect(page.locator('#today-punch')).toHaveCount(0);
  }
});

test('быстрая смена разделов не оставляет активную подписку «Сегодня»', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.evaluate(() => { window.navigate('today'); window.navigate('me'); });
  await expect(page.locator('#view-me.active #punch-btn')).toBeVisible();
  const calls = await page.evaluate(() => window.state.timers.length);
  expect(calls).toBe(1);
});

for (const error of [true, false]) {
  test('сохранение отметки после перехода не открывает описание на другом экране, ошибка ' + error, async ({ page }) => {
    await prepare(page, 'ivanov');
    const gate = Promise.withResolvers();
    const url = '**/api/punches';
    await page.route(statusUrl, r => r.fulfill({ json: { on_shift: true, now: date + 'T13:00:00', today: date } }));
    await page.route(url, async r => {
      await gate.promise;
      return error ? fail(r, 'Ошибка прежней отметки') : r.fulfill({ json: {
        status: { on_shift: false }, message: 'Уход подтверждён', punch: { id: 801, kind: 'OUT' },
      } });
    });
    await open(page, 'today');
    await expect(page.locator('#today-punch')).toHaveText('Ушёл');
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '#today-punch')]);
    try {
      await open(page, 'me');
      await expect(page.locator('#view-me.active')).toBeVisible();
    } finally { gate.resolve(); }
    await (await req.response()).finished();
    await settle(page);
    await expect(page.locator('#modal-backdrop')).toBeHidden();
    await expect(page.locator('#toast-host')).not.toContainText(error ? 'Ошибка прежней отметки' : 'Уход подтверждён');
  });
}

test('ответ первой карточки не перебивает выбранную следом и не создаёт лишних ошибок', async ({ page }) => {
  await prepare(page, 'gromova');
  const gate = Promise.withResolvers();
  const first = '**/api/stays/reservations/813/card';
  const calls = [];
  await page.route(mineUrl, r => r.fulfill({ json: { date, reservations: [reservation, { ...reservation, reservation_id: 814 }] } }));
  await page.route(boardUrl, r => r.fulfill({ json: { at_work_now: 3, expected_now: 4, yet_to_come: [{ already_started: true, employee_id: 712 }] } }));
  await page.route('**/api/stays/reservations/*/history', r => r.fulfill({ json: [] }));
  await page.route(first, async r => { calls.push('813'); await gate.promise; return fail(r, 'Ошибка 813'); });
  await page.route('**/api/stays/reservations/814/card', r => { calls.push('814'); return fail(r, 'Ошибка 814'); });
  await open(page, 'today');
  const card = page.locator('#view-today [data-reservation="813"]');
  await expect(card).toContainText('без объекта');
  await expect(card).toContainText('Встреча');
  await expect(page.locator('[data-late]')).toContainText('712');
  const [req] = await Promise.all([page.waitForRequest(first), card.click()]);
  try {
    await card.click();
    await click(page, '#view-today [data-reservation="814"]');
    await toast(page, 'Не удалось открыть бронь');
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await settle(page);
  expect(calls).toEqual(['813', '814']);
  await expect(page.locator('#toast-host .toast').filter({ hasText: 'Не удалось открыть бронь' })).toHaveCount(1);
});

test('ошибка обновления списка переводит фокус с исчезнувшей карточки на повтор', async ({ page }) => {
  await prepare(page, 'gromova');
  await page.route(mineUrl, r => r.fulfill({ json: { date, reservations: [reservation] } }));
  await open(page, 'today');
  const card = page.locator('#view-today [data-reservation="813"]');
  await expect(card).toBeVisible();
  await card.focus();
  await page.route(mineUrl, r => fail(r, 'Недоступно'));
  await refresh(page);
  await expect(page.locator('[data-today-retry=mine]')).toBeFocused();
});

test('при сохранении в «Моих отметках» повторный вход и опрос не создают параллельного запроса', async ({ page }) => {
  await prepare(page, 'ivanov');
  const gate = Promise.withResolvers();
  const url = '**/api/punches';
  const calls = [];
  const status = { now: date + 'T10:00:00', today: date, on_shift: false };
  await page.route(statusUrl, r => { calls.push('status'); return r.fulfill({ json: status }); });
  await page.route(url, async r => {
    await gate.promise;
    return r.fulfill({ json: { message: 'Приход сохранён', status: { ...status, on_shift: true } } });
  });
  await open(page, 'me');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#punch-btn')]);
  try {
    await refresh(page);
    await open(page, 'me');
    await settle(page);
    expect(calls).toEqual(['status']);
    await open(page, 'today');
  } finally { gate.resolve(); }
  await (await req.response()).finished();
  await toast(page, 'Приход сохранён');
  await expect(page.locator('#view-today.active')).toBeVisible();
});

test('повтор всех блоков с клавиатуры отправляется один раз и возвращает фокус приветствию', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.evaluate(async () => (await import('/static/js/app.js')).applyMe({}));
  const gate = Promise.withResolvers();
  let attempts = 0;
  await page.route(statusUrl, async r => {
    if (++attempts === 1) return fail(r, 'Нет связи');
    await gate.promise;
    return r.fulfill({ json: { on_shift: false, now: date + 'T09:00:00', today: date } });
  });
  await open(page, 'today');
  const retry = page.locator('[data-today-retry=all]');
  try {
    await retry.press('Enter');
    await expect(retry).toHaveAttribute('aria-disabled', 'true');
    await retry.press('Enter');
  } finally { gate.resolve(); }
  await expect(page.locator('.today-hello')).toBeFocused();
  expect(attempts).toBe(2);
});

test('если при обновлении исчезают все блоки, фокус переходит с брони на приветствие', async ({ page }) => {
  await prepare(page, 'gromova');
  await page.evaluate(async () => (await import('/static/js/app.js')).applyMe({ permissions: ['stays.mine'] }));
  await page.route(mineUrl, r => r.fulfill({ json: { date, reservations: [reservation] } }));
  await page.route(statusUrl, r => fail(r, 'Нет статуса'));
  await open(page, 'today');
  await expect(page.locator('[data-today-retry=status]')).toBeVisible();
  await page.locator('[data-reservation="813"]').focus();
  await page.route(mineUrl, r => fail(r, 'Нет броней'));
  await refresh(page);
  await expect(page.locator('[data-today-retry=all]')).toBeVisible();
  await expect(page.locator('.today-hello')).toBeFocused();
});

for (const selector of ['#today-punch', '#punch-btn', '[data-reservation="813"]']) {
  test('смена пользователя в другой вкладке непосредственно перед нажатием ' + selector, async ({ page }) => {
    await prepare(page, 'gromova');
    await page.route(mineUrl, r => r.fulfill({ json: { date, reservations: [reservation] } }));
    await page.route(statusUrl, r => r.fulfill({ json: { on_shift: false, now: date + 'T09:00:00', today: date } }));
    await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
    const writes = [];
    page.on('request', r => { if (r.method() === 'POST' || r.url().includes('/813/card')) writes.push(r.url()); });
    await open(page, selector === '#punch-btn' ? 'me' : 'today');
    await page.locator(selector).evaluate(button => {
      document.cookie = 'tt_auth_context=signed-out; path=/';
      button.click();
    });
    await expect(page.locator('#login-screen')).toBeVisible();
    expect(writes).toEqual([]);
  });
}

for (const [section, button] of [['today', '#today-punch'], ['me', '#punch-btn']]) {
  test('подтверждённый уход открывает описание переработки на экране ' + section, async ({ page }) => {
    await prepare(page, 'ivanov');
    const status = { now: date + 'T19:05:00', today: date, shift, session_start: date + 'T09:00:00' };
    await page.route(statusUrl, r => r.fulfill({ json: { ...status, on_shift: true, punch_out_allowed: true } }));
    await page.route('**/api/punches', r => r.fulfill({ json: {
      status: { ...status, on_shift: false }, message: 'Уход подтверждён', punch: { id: 801, kind: 'OUT' },
    } }));
    await open(page, section);
    await expect(page.locator(button)).toContainText('Ушёл');
    await click(page, button);
    await expect(page.locator('#modal .modal-head h3')).toHaveText('Описание переработки');
  });
}

test('сводка показывает первых пятерых опоздавших и число остальных', async ({ page }) => {
  await prepare(page, 'gromova');
  const late = Array.from({ length: 7 }, (_, i) => ({ employee_id: 711 + i, already_started: true }));
  await page.route(boardUrl, r => r.fulfill({ json: { at_work_now: 0, expected_now: 7, yet_to_come: late } }));
  await open(page, 'today');
  await expect(page.locator('#view-today [data-late]')).toContainText('711, 712, 713, 714, 715 и ещё 2');
});

test('плановый уход и два интервала присутствия видны при открытой смене', async ({ page }) => {
  await prepare(page, 'ivanov');
  const status = {
    today: date, now: date + 'T15:00:00', shift, on_shift: true, punch_out_allowed: true,
    session_start: date + 'T09:00:00', planned_end: date + 'T19:00:00',
    expected: [['09:00', '13:00'], ['14:00', '19:00']],
  };
  await page.route(statusUrl, r => r.fulfill({ json: status }));
  await open(page, 'today');
  await expect(page.locator('#view-today .today-shift-v')).toContainText('На смене с 09:00 · до 19:00');
  await open(page, 'me');
  await expect(page.locator('#punch-btn')).toContainText('нажать в 19:00');
  await expect(page.locator('#view-me .me-shift .sub')).toHaveText('ожидается: 09:00–13:00, 14:00–19:00');
});
