import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
});

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });

const click = (page, s) => page.locator(s).click();
const templates = ['night', 'tasks'].map(domain => ({ domain, title: domain, text: domain,
  default: 'Исходный', customized: true, placeholders: ['{date}'] }));

test.beforeEach(async ({ page }) => {
  // Все запросы перехвачены, включая отправку в чат, почту и сохранение настроек.
  await page.route('**/api/notify/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/config') && route.request().method() === 'GET') {
      return route.fulfill({ json: { config: { ready: { telegram: true }, telegram: {}, email: {} },
        chats: [{ chat_id: -41, title: 'Ночь', username: 'desk', kind: 'group', last_seen: '2027-01-01', used_by: ['Приём'] },
          { chat_id: -42, title: 'День', available: false, used_by: [] }] } });
    }
    if (path.endsWith('/templates')) return route.fulfill({ json: { templates } });
    return fail(route, 'Отказ ' + path.split('/').at(-1));
  });
});

const open = page => page.goto('/#/settings/notify');

test('ошибка загрузки шаблонов не разрешает запись пустого текста', async ({ page }) => {
  await page.route('**/api/notify/templates', route => fail(route, 'Шаблоны недоступны'), { times: 1 });
  await open(page);
  await expect(page.locator('#nt-save')).toBeVisible();
  await expect(page.locator('#np-save')).toHaveCount(0);
  await expect(page.locator('#st-body')).toContainText('Шаблоны недоступны');
  await page.locator('#st-body').getByRole('button', { name: 'Повторить' }).click();
  await expect(page.locator('#np-text')).toHaveValue('night');
});

test('проверка бота, обновление чатов и подтверждение тестовой доставки', async ({ page }) => {
  await open(page);
  await click(page, '#nt-check');
  await toast(page, 'Отказ check');
  await page.route('**/api/notify/telegram/check', route => route.fulfill({ json: { bot: { username: 'desk', first_name: 'Отель' } } }));
  await click(page, '#nt-check');
  await expect(page.locator('#nt-result')).toContainText('@desk (Отель)');
  await expect(page.locator('[data-tg-test="-42"]')).toBeDisabled();
  await expect(page.locator('tr').filter({ hasText: 'День' })).toContainText('Бот удалён');
  await click(page, '#nt-chats');
  await toast(page, 'Отказ chats');
  await page.route('**/api/notify/telegram/chats', route => route.fulfill({ json: { seen: 2, added: 1 } }));
  await click(page, '#nt-chats');
  await toast(page, 'найдено 2, добавлено 1');
  const send = () => click(page, '[data-tg-test="-41"]');
  await send();
  const result = page.locator('#nt-test-result');
  await expect(result).toContainText('Отказ test');
  const url = '**/api/notify/telegram/test';
  for (const message_id of [0, 33]) {
    await page.route(url, route => route.fulfill({ json: { message_id } }), { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(url), send()]);
    expect(req.postDataJSON()).toEqual({ chat_id: -41 });
    await expect(result).toContainText(message_id ? 'принял тестовое' : 'не подтвердил');
  }
});

test('ошибки настроек, тест почты и выгрузка журнала', async ({ page }) => {
  await page.route('**/api/notify/config', route => fail(route, 'Ошибка чтения'), { times: 1 });
  await open(page);
  await expect(page.locator('#st-body')).toContainText('Ошибка чтения');
  await page.reload();
  await click(page, '#nt-save');
  await toast(page, 'Введите шестизначный код');
  await page.fill('#nt-code', '012345');
  await click(page, '#nt-save');
  await expect(page.locator('#nt-code')).toHaveValue('');
  await toast(page, 'Отказ config');
  await page.route('**/api/notify/config', route => fail(route, 'Ошибка почты'), { times: 1 });
  await page.fill('#ne-code', '012345');
  await click(page, '#ne-save');
  await toast(page, 'Ошибка почты');
  await page.locator('#ne-test-to').fill('test@example.invalid');
  await click(page, '#ne-test');
  await expect(page.locator('#ne-result')).toContainText('Отказ test');
  await page.route('**/api/notify/dispatches/export.csv', r => r.fulfill({ body: 'id,name' }));
  const [download] = await Promise.all([page.waitForEvent('download'), click(page, '#nt-csv')]);
  expect(download.suggestedFilename()).toBe('otpravki.csv');
});

test('шаблон выбранного раздела поддерживает предпросмотр и возврат к исходному тексту', async ({ page }) => {
  await open(page);
  await page.locator('#np-domain').selectOption('tasks');
  await expect(page.locator('#np-text')).toHaveValue('tasks');
  await click(page, '[data-ph]');
  await expect(page.locator('#np-text')).toHaveValue('tasks{date}');
  await click(page, '#np-preview');
  await toast(page, 'Отказ preview');
  const path = '**/api/notify/templates/tasks';
  await page.route(path + '/preview', r => r.fulfill({ json: { text: 'Задачи за день' } }));
  await click(page, '#np-preview');
  await expect(page.locator('#modal pre')).toHaveText('Задачи за день');
  await click(page, '#modal [data-cancel]');
  await click(page, '#np-save');
  await toast(page, 'Отказ tasks');
  const reset = async () => {
    await click(page, '#np-reset');
    await click(page, '[data-yes]');
  };
  await page.route(path, route => fail(route, 'Не сброшено'), { times: 1 });
  await reset();
  await toast(page, 'Не сброшено');
  await page.route(path, route => route.fulfill({ json: {} }));
  const [req] = await Promise.all([page.waitForRequest(path), reset()]);
  expect(req.postDataJSON()).toEqual({ text: 'Исходный' });
  await toast(page, 'Шаблон сброшен');
});
