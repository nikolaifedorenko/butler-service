import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
});

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });

const click = (page, selector) => page.locator(selector).click();
const save = page => click(page, '#modal [data-save]');
const open = page => page.evaluate(() => window.navigate('access'));

async function fixture(page) {
  const data = await (await page.request.get('/api/access')).json();
  const [first, second] = data.users;
  const grants = { [data.permissions[0].key]: 'allow', [data.permissions[1].key]: 'deny' };
  data.roles.push({ ...data.roles[0], builtin: false, role: 'test_role', title: 'Тестовая', users: 0, rank: 10, max_assignable_rank: -1 });
  data.groups = [{ id: 42, name: 'Смена', description: 'Вечер', members: [first.id], grants }];
  first.groups = [42];
  first.grants = grants;
  const writes = [];
  await page.route('**/api/access', route => route.fulfill({ json: data }));
  await page.route('**/api/access/**', route => {
    const req = route.request();
    writes.push([req.method(), new URL(req.url()).pathname, req.postDataJSON()]);
    return route.fulfill({ json: { ok: true } });
  });
  await open(page);
  await expect(page.locator('#rl-add')).toBeVisible();
  return { first, second, writes };
}

test('создание, изменение и удаление пользовательской роли с обработкой отказов', async ({ page }) => {
  const { writes } = await fixture(page);
  for (const [button, name, path, method] of [
    ['#rl-add', 'Ночная', '/api/access/roles', 'POST'],
    ['[data-role-set=test_role]', 'Старшая', '/api/access/roles/test_role/settings', 'PUT'],
  ]) {
    await click(page, button);
    await page.locator('#rl-title').fill(' ' + name + ' ');
    await page.route('**' + path, route => fail(route, 'Отказ ' + method), { times: 1 });
    await save(page);
    await toast(page, 'Отказ ' + method);
    await expect(page.locator('#rl-title')).toHaveValue(' ' + name + ' ');
    await Promise.all([page.waitForResponse('**/api/access'), save(page)]);
    expect(writes.at(-1)).toEqual([method, path, { title: name, rank: 10, max_assignable_rank: -1 }]);
  }
  const remove = async () => {
    await click(page, '[data-role-del=test_role]');
    await click(page, '#modal [data-yes]');
  };
  await page.route('**/api/access/roles/test_role', route => fail(route, 'Роль занята'), { times: 1 });
  await remove();
  await toast(page, 'Роль занята');
  await remove();
  await toast(page, 'Роль удалена');
  expect(writes.at(-1).slice(0, 2)).toEqual(['DELETE', '/api/access/roles/test_role']);
});

test('поиск в составе группы сохраняет выбранных скрытых участников', async ({ page }) => {
  const { first, second, writes } = await fixture(page);
  await click(page, '#ac-tabs [data-t=groups]');
  await page.locator('#ag-name').fill('Резерв');
  await page.locator('#ag-desc').fill('Подмена');
  await page.route('**/api/access/groups', route => fail(route, 'Занято'), { times: 1 });
  await click(page, '#ag-add');
  await toast(page, 'Занято');
  await click(page, '#ag-add');
  await toast(page, 'Группа создана');
  expect(writes[0]).toEqual(['POST', '/api/access/groups', { name: 'Резерв', description: 'Подмена' }]);
  await click(page, '[data-g-grants="42"]');
  await expect(page.locator('#modal')).toContainText('Права группы');
  await click(page, '#modal [data-cancel]');
  await click(page, '[data-g-members="42"]');
  await page.locator('#agm-q').fill(second.username.toUpperCase());
  await expect(page.locator('.v4-user-check input[value="' + first.id + '"]')).toBeHidden();
  await page.locator('.v4-user-check input[value="' + second.id + '"]').check();
  await page.route('**/api/access/groups/42/members', route => fail(route, 'Состав устарел'), { times: 1 });
  await save(page);
  await toast(page, 'Состав устарел');
  await save(page);
  await toast(page, 'Состав сохранён');
  expect(writes[1]).toEqual(['PUT', '/api/access/groups/42/members', { user_ids: [first.id, second.id] }]);
  await click(page, '[data-g-del="42"]');
  await click(page, '#modal [data-yes]');
  await expect.poll(() => writes.at(-1).slice(0, 2)).toEqual(['DELETE', '/api/access/groups/42']);
});

test('индивидуальные права и группа видны в строке пользователя без записи при отмене', async ({ page }) => {
  const { first, writes } = await fixture(page);
  await click(page, '#ac-tabs [data-t=users]');
  const button = page.locator('[data-u="' + first.id + '"]');
  await expect(button.locator('xpath=ancestor::tr')).toContainText('Смена');
  await button.click();
  await expect(page.locator('#modal')).toContainText('Индивидуальные права');
  await click(page, '#modal [data-cancel]');
  expect(writes).toEqual([]);
});

test('отказ справочника и неверный ответ правил задач не маскируются под пустые списки', async ({ page }) => {
  await page.route('**/api/access', route => fail(route, 'Ошибка доступа'));
  await page.route('**/api/tasks/rules', route => route.fulfill({ json: { roles: [] } }), { times: 1 });
  await open(page);
  await expect(page.locator('#ac-body')).toContainText('Ошибка доступа');
  await click(page, '#ac-tabs [data-t=task-rules]');
  await expect(page.locator('#ac-body')).toContainText('Не удалось загрузить правила задач');
  await click(page, '#task-rules-retry');
  await expect(page.locator('#task-rules-title')).toBeVisible();
});

test('ошибка записи прав сохраняет выбор до успешного повтора', async ({ page }) => {
  const { writes } = await fixture(page);
  await click(page, '[data-role=test_role]');
  const dialog = page.getByRole('dialog');
  await dialog.locator('summary').first().click();
  const input = dialog.locator('select:visible').first();
  await input.selectOption('deny');
  await page.route('**/api/access/roles/test_role', route => fail(route, 'Изменение не принято'), { times: 1 });
  await save(page);
  await toast(page, 'Изменение не принято');
  await expect(input).toHaveValue('deny');
  await save(page);
  await toast(page, 'Права роли сохранены');
  expect(Object.values(writes[0][2].grants)).toContain('deny');
});
