import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
});

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });

async function shift(page) {
  const { reports } = await (await page.request.get('/api/night/reports')).json();
  const { id } = reports.find(r => r.status === 'closed');
  const { report } = await (await page.request.get('/api/night/reports/' + id)).json();
  Object.assign(report, { status: 'open', readonly: false, closed_at: null,
    interceptions: [{ area_name: 'Лобби', from_user_name: 'Первый', to_user_name: 'Второй', ts: report.deadline }] });
  await page.route('**/api/night/today', route => route.fulfill({ json: { available: true, report } }));
  await page.route('**/api/night/reports/*/dispatch', route => fail(route, 'Отправка запрещена в тесте'));
  await page.route('**/api/notify/dispatches/*/resend', route => fail(route, 'Повтор запрещён в тесте'));
  return report;
}

test('отчёт повторяет загрузку и переоткрытие объекта после отказов', async ({ page }) => {
  const report = await shift(page);
  const area = report.areas.find(a => a.zone_id && a.items.length);
  area.status = 'done';
  const path = '**/api/night/sections/' + area.id + '/reopen';
  await page.route(path, route => route.fulfill({ json: { ok: true } }));
  await page.route(path, route => fail(route, 'Объект занят'), { times: 1 });
  await page.route('**/api/night/today', route => fail(route, 'Отчёт недоступен'), { times: 1 });
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-body')).toContainText('Отчёт недоступен');
  await page.locator('#night-refresh').click();
  await page.locator('[data-zone-open="' + area.zone_id + '"]').click();
  await expect(page.locator('#night-body')).toContainText('Первый');
  const reopen = page.locator('[data-sec-reopen="' + area.id + '"]');
  await reopen.click();
  await toast(page, 'Объект занят');
  await reopen.click();
  await toast(page, 'Область переоткрыта');
});

test('перехват первого объекта зоны требует подтверждения', async ({ page }) => {
  const report = await shift(page);
  const area = report.areas.find(a => a.zone_id && a.status !== 'done');
  const requests = [];
  await page.route('**/api/night/sections/*/take', route => {
    const body = route.request().postDataJSON();
    requests.push(body.ack);
    return body.ack ? route.fulfill({ json: { warning: 'Перехват подтверждён' } })
      : fail(route, { interception: true, message: 'Занято коллегой' });
  });
  await page.evaluate(() => window.navigate('night'));
  await page.locator('[data-zone-open="' + area.zone_id + '"]').click();
  await page.locator('#night-first-free').click();
  await expect(page.locator('#modal')).toContainText('Занято коллегой');
  await page.locator('[data-yes]').click();
  await toast(page, 'Перехват подтверждён');
  expect(requests).toEqual([false, true]);
});

async function defects(page) {
  const report = await shift(page);
  const counts = { total: 2, sendable: 1, dispatched: 1, fixed_after_dispatch: 1 };
  const group = { service_id: 81, service_name: 'Служба', ready: true, counts, channels: ['email', 'telegram'],
    chat_ids: [1], email_to: ['test@example.invalid'], defects: [
      { id: 80, area: 'Холл', kind: 'bad', text: 'Свет', sendable: true, media: [{ url: 'data:image/png;base64,AA==' }] },
      { id: 81, area: 'Вход', kind: 'fixed', text: 'Дверь', fixed_after_dispatch: true },
    ] };
  const data = { report, counts, groups: [group], transport: { email: true },
    dispatches: ['failed', 'sent', 'queued'].map((status, i) => ({ id: 1 + i, status, can_retry: !i, attempts: 2,
      status_title: status, message: 'Проверка света', error: i ? '' : 'Недоступно', ts: report.deadline })) };
  await page.route('**/api/night/reports/*/defects', route => route.fulfill({ json: data }));
  await page.evaluate(() => window.navigate('night'));
  await page.locator('#night-defects').click();
  return group;
}

test('журнал показывает текст и различает сбой запроса, отказ доставки и успешный повтор', async ({ page }) => {
  await defects(page);
  await page.locator('[data-msg="1"]').click();
  await expect(page.locator('#modal pre')).toHaveText('Проверка света');
  await page.locator('#modal [data-cancel]').click();
  const retry = page.locator('[data-retry]');
  await expect(retry).toHaveCount(1);
  const url = '**/api/notify/dispatches/1/resend';
  await retry.click();
  await toast(page, 'Повтор запрещён');
  for (const status of ['failed', 'sent']) {
    await page.route(url, route => route.fulfill({ json: { dispatch: { status, error: 'Отказ' } } }), { times: 1 });
    await retry.click();
    await toast(page, status === 'sent' ? 'Доставлено при повторе' : 'Повтор не удался: Отказ');
  }
});

test('выбор не содержит уже исправленные позиции после обновления', async ({ page }) => {
  const group = await defects(page);
  await page.locator('[data-def="80"]').check();
  await expect(page.locator('#df-sel')).toBeEnabled();
  group.defects[0].sendable = false;
  group.counts.sendable = 0;
  await page.locator('#df-sent').check();
  await expect(page.locator('[data-def="80"]')).toBeDisabled();
  await expect(page.locator('#df-sel')).toBeDisabled();
});

test('частичный результат отправки службе сообщает об очереди, ошибках и пропуске', async ({ page }) => {
  await defects(page);
  const url = '**/api/night/reports/*/dispatch';
  await page.route(url, route => route.fulfill({ json: { sent: 1, marked: 1, queued: 2, failed: 1,
    skipped: [{ service_name: 'Почта', problems: ['Нет адреса'] }] } }));
  await page.locator('[data-send-service="81"]').click();
  const [req] = await Promise.all([page.waitForRequest(url), page.locator('[data-yes]').click()]);
  expect(req.postDataJSON()).toEqual({ mode: 'all', service_ids: [81] });
  for (const text of ['ошибок доставки: 1', 'ещё отправляется: 2', 'Почта: Нет адреса']) await toast(page, text);
});

test('отказы при работе с областью сохраняют введённый комментарий', async ({ page }) => {
  const report = await shift(page);
  const area = report.areas.find(a => a.zone_id && a.items.length);
  area.status = 'free';
  const take = '**/api/night/sections/*/take';
  await page.route(take, r => fail(r, 'Сбой захвата'));
  await page.route(take, r => r.fulfill({ json: { already: true } }), { times: 1 });
  await page.route('**/api/night/sections/*/close', r => fail(r, 'Сбой закрытия'));
  await page.route('**/api/night/items/*/answer', r => fail(r, 'Ошибка отметки'));
  await page.evaluate(() => window.navigate('night'));
  await page.locator('[data-zone-open="' + area.zone_id + '"]').click();
  await page.locator('[data-sec-open="' + area.id + '"]').click();
  await page.locator('[data-sec-take]').click();
  await toast(page, 'Сбой захвата');
  await page.locator('[data-sec-close]').click();
  await toast(page, 'Сбой закрытия');
  await page.locator('[data-ans=ok]').first().click();
  await toast(page, 'Ошибка отметки');
  await page.locator('[data-cmt]').first().click();
  await page.locator('#ni-comment').fill('Проверить дверь');
  await page.route('**/api/night/items/*/answer', r => fail(r, 'Комментарий не принят'));
  await page.locator('#modal [data-ok]').click();
  await toast(page, 'Комментарий не принят');
  await expect(page.locator('#ni-comment')).toHaveValue('Проверить дверь');
});

test('закрытая зона и объект допускают повторное открытие только при доступном отчёте', async ({ page }) => {
  const report = await shift(page);
  const area = report.areas.find(a => a.zone_id);
  for (const a of report.areas) a.status = 'done';
  await page.route('**/api/night/sections/*/reopen', route => fail(route, 'Уже открыта'));
  await page.evaluate(() => window.navigate('night'));
  await page.locator('[data-zone-open="' + area.zone_id + '"]').click();
  await page.locator('#night-first-free').click();
  await toast(page, 'В зоне все объекты закрыты');
  await page.locator('[data-sec-open="' + area.id + '"]').click();
  await page.locator('[data-sec-reopen]').click();
  await toast(page, 'Уже открыта');
  report.readonly = true;
  await page.locator('#night-refresh').click();
  await expect(page.locator('[data-sec-reopen]')).toHaveCount(0);
});

test('ошибка чтения недостатков и предпросмотра не приводит к отправке', async ({ page }) => {
  await defects(page);
  await page.route('**/api/night/reports/*/defects/preview', r => fail(r, 'Не удалось проверить'));
  await page.locator('#df-preview').click();
  await toast(page, 'Не удалось проверить');
  await page.locator('#modal [data-cancel]').click();
  await page.route('**/api/night/reports/*/defects', r => fail(r, 'Журнал недоступен'));
  await page.locator('#night-defects').click();
  await toast(page, 'Журнал недоступен');
  await expect(page.locator('#df-all')).toHaveCount(0);
});

test('отказ завершения проверки каров и сохранения отметки оставляет форму открытой', async ({ page }) => {
  await shift(page);
  await page.route('**/api/night/reports/*/cars', r => r.fulfill({ json: { total: 1, checked: 0, unchecked: 1,
    list: [{ car: { id: 81, number: '101', status: 'free' }, checked: false }] } }));
  await page.route('**/api/night/reports/*/cars/finish', r => fail(r, 'Сбой завершения'));
  await page.route('**/api/night/reports/*/cars/81/check', r => fail(r, 'Отметка не принята'));
  await page.evaluate(() => window.navigate('night'));
  await page.locator('#night-cars-open').click();
  await page.locator('#modal [data-finish]').click();
  await toast(page, 'Сбой завершения');
  await page.locator('[data-car-check="81"]').click();
  await page.locator('#nc-comment').fill('Осмотр');
  await page.locator('#modal [data-ok]').click();
  await toast(page, 'Отметка не принята');
  await expect(page.locator('#nc-comment')).toHaveValue('Осмотр');
});

test('в закрытом отчёте объект можно просмотреть без захвата', async ({ page }) => {
  const report = await shift(page);
  const area = report.areas.find(a => a.zone_id && a.items.length);
  report.readonly = true;
  report.status = 'closed';
  const writes = [];
  await page.route('**/api/night/sections/**', route => {
    writes.push(route.request().method());
    return fail(route, 'Только просмотр');
  });
  await page.evaluate(() => window.navigate('night'));
  await page.locator('[data-zone-open="' + area.zone_id + '"]').click();
  await page.locator('[data-sec-open="' + area.id + '"]').click();
  await expect(page.locator('.night-item').first()).toBeVisible();
  await expect(page.locator('[data-ans], [data-sec-reopen]')).toHaveCount(0);
  expect(writes).toEqual([]);
});
