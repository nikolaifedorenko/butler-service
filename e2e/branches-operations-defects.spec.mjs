import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

const report = { id: 712, date: '2026-11-28', deadline: '2026-11-29T08:00:00+03:00', zones: [], areas: [] };
const path = '**/api/night/reports/712/';
const counts = { sendable: 1, total: 3, dispatched: 2 };
const group = { service_id: 52, service_name: 'Ремонт', ready: true, channels: ['email'], counts, defects: [
  { id: 91, area: 'Вход', kind: 'bad', text: 'Лампа', sendable: true, answered_by_name: 'Смена' },
  { id: 92, area: 'Стойка', kind: 'bad', text: 'Замок', dispatched: true, dispatched_at: report.deadline },
  { id: 93, area: 'Холл', kind: 'bad', text: 'Свет', dispatched: true },
] };
const click = (page, selector) => page.locator(selector).click();
const panel = page => page.locator('#modal');
async function show(page, response, canSend = true) {
  await login(page, 'admin');
  if (!canSend) await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'night.dispatch'); });
  await page.route('**/api/night/**', r => r.fulfill({ status: 403, json: { detail: 'Запрос отклонён' } }));
  await page.route('**/api/night/today', r => r.fulfill({ json: { available: true, report } }));
  await page.route(path + 'defects', r => r.fulfill({ json: { report, duty: 'Смена', ...response } }));
  await page.evaluate(() => window.navigate('night'));
  await click(page, '#night-defects');
}

test('без права отправки можно открыть текст из журнала без повторной отправки', async ({ page }) => {
  await show(page, { groups: [group], counts, dispatches: [{ id: 873, status: 'sent', attempts: 1, message: 'Ремонт лампы' }] }, false);
  await expect(panel(page)).toContainText('night.dispatch');
  await expect(page.locator('[data-def="92"]')).toBeDisabled();
  await expect(page.locator('[data-def="93"]')).toBeDisabled();
  await click(page, '[data-def="91"]');
  await expect(page.locator('#df-sel')).toBeDisabled();
  await expect(page.locator('#df-all')).toBeDisabled();
  await click(page, '[data-msg="873"]');
  await expect(panel(page).locator('pre')).toHaveText('Ремонт лампы');
  await expect(panel(page)).not.toContainText('Ошибка:');
});

test('при пустом списке показывается отсутствие сообщений для отправки', async ({ page }) => {
  await show(page, {});
  await expect(panel(page)).toContainText('Недостатков к отправке нет');
  await page.route(path + 'defects/preview', r => r.fulfill({ json: {} }));
  await click(page, '#df-preview');
  await expect(panel(page)).toContainText('Отправлять нечего');
  await expect(panel(page)).toContainText('всё к отправке');
});

test('предпросмотр без каналов и подтверждённая отправка отражают состав выбора', async ({ page }) => {
  await show(page, { groups: [group], counts });
  const item = page.locator('[data-def="91"]');
  await item.check();
  await item.uncheck();
  await expect(page.locator('#df-sel')).toBeDisabled();
  await page.route(path + 'defects/preview', r => r.fulfill({ json: { messages: [{ service_name: 'Ремонт', message: 'Лампа' }] } }));
  await click(page, '#df-preview');
  await expect(panel(page)).toContainText('каналы не заполнены');
  await click(page, '#modal [data-cancel]');
  await item.check();
  await page.route(path + 'dispatch', r => r.fulfill({ json: { sent: 1, marked: 1, failed: 0, queued: 0 } }));
  const [req] = await Promise.all([page.waitForRequest(path + 'dispatch'), click(page, '#df-sel')]);
  expect(req.postDataJSON()).toEqual({ mode: 'selected', item_ids: [91] });
  await expect(page.locator('.toast.ok')).toContainText('отправлено 1');
  await expect(item).not.toBeChecked();
});

test('группа без настроенного канала объясняет причину и не предлагает отправку службе', async ({ page }) => {
  await show(page, { groups: [{ ...group, ready: false, channels: undefined, problems: ['Нет каналов'] }], counts });
  await expect(panel(page)).toContainText('Нельзя отправить: Нет каналов');
  await expect(page.locator('[data-send-service]')).toHaveCount(0);
});

test('подтверждение для службы перечисляет оба канала и позволяет отменить отправку', async ({ page }) => {
  await show(page, { groups: [{ ...group, channels: ['telegram', 'email'], chat_ids: [19], email_to: ['test@example.test'] }], counts });
  const writes = [];
  await page.route(path + 'dispatch', r => { writes.push(r.request()); return r.abort(); });
  await click(page, '[data-send-service="52"]');
  await expect(panel(page)).toContainText('Каналы: telegram, email');
  await click(page, '#modal [data-no]');
  expect(writes).toEqual([]);
});

test('Недоступные группы видны до отправки, доступные получают отчёт', async ({ page }) => {
  const mixed = { ...group, channels: ['telegram'], chat_ids: [-41], unavailable_chat_ids: [-42] };
  await show(page, { groups: [mixed], counts, transport: { telegram: true } });
  const warning = panel(page).locator('.defect-group [role=status]');
  await expect(warning).toContainText('Недоступные группы Telegram');
  await expect(warning).toContainText('-42');
  await expect(warning).not.toContainText('-41');
  await expect(panel(page)).toContainText('чат · 1');
  await expect(panel(page)).not.toContainText('Нельзя отправить');
  await page.route(path + 'dispatch', route => route.fulfill({ json: { sent: 1, marked: 1 } }));
  await click(page, '#df-all');
  await expect(panel(page)).toContainText('Ремонт');
  await expect(panel(page)).toContainText('-42');
  await click(page, '#modal [data-no]');
  await click(page, '#night-defects');
  await click(page, '[data-send-service="52"]');
  await expect(panel(page)).toContainText('-42');
  const [request] = await Promise.all([page.waitForRequest(path + 'dispatch'), click(page, '#modal [data-yes]')]);
  expect(request.postDataJSON()).toEqual({ mode: 'all', service_ids: [52] });
  await expect(page.locator('.toast.ok')).toContainText('отправлено 1');
});

test('Когда недоступны все группы, отчёт не обещает доставку в Telegram', async ({ page }) => {
  await show(page, { groups: [{ ...group, ready: false, channels: [], chat_ids: [],
    unavailable_chat_ids: [-42], problems: ['Нет доступных групп'] }], counts, transport: { telegram: true } });
  await expect(panel(page)).toContainText('Недоступные группы Telegram');
  await expect(panel(page)).toContainText('Нельзя отправить');
  await expect(page.locator('[data-send-service]')).toHaveCount(0);
});

test('Предпросмотр показывает недоступные группы и сохраняет выбор позиций', async ({ page }) => {
  const mixed = { ...group, channels: ['email'], chat_ids: [], unavailable_chat_ids: [-42] };
  await show(page, { groups: [mixed], counts, transport: { email: true } });
  await page.route(path + 'defects/preview', route => route.fulfill({ json: { messages: [
    { service_name: 'Ремонт', channels: ['email'], unavailable_chat_ids: [-42], message: 'Лампа' },
  ] } }));
  await page.locator('[data-def="91"]').check();
  await click(page, '#df-preview');
  await expect(panel(page)).toContainText('Предпросмотр сообщений');
  await expect(panel(page)).toContainText('Недоступные группы Telegram');
  await expect(panel(page)).toContainText('-42');
  await click(page, '#modal [data-cancel]');
  await expect(page.locator('[data-def="91"]')).toBeChecked();
  await page.route(path + 'dispatch', route => route.fulfill({ json: { sent: 1, marked: 1 } }));
  const [request] = await Promise.all([page.waitForRequest(path + 'dispatch'), click(page, '#df-sel')]);
  expect(request.postDataJSON()).toEqual({ mode: 'selected', item_ids: [91] });
});
