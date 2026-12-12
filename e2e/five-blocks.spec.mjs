import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });

const block = { id: 83, title: 'Группа', start: '2027-01-01', end: '2027-01-04', nights: 3, top: [], version: 5 };
const list = '**/api/stays/blocks?*';
async function open(page, user = 'admin') {
  await login(page, user);
  await page.evaluate(() => window.navigate('stays'));
  await page.locator('#view-stays [data-stab=blocks]').click();
}

test('блок можно удалить только после успешной проверки актуальной версии', async ({ page }) => {
  await page.route(list, route => route.fulfill({ json: { rows: [block], total: 1 } }));
  await page.route('**/api/stays/blocks/83', route => route.fulfill({ json: block }));
  const writes = [];
  await page.route('**/api/stays/blocks/83?*', route => {
    writes.push([route.request().method(), new URL(route.request().url()).search]);
    return writes.length === 1 ? fail(route, 'Ошибка предпросмотра') : route.fulfill({ json: { diff: {} } });
  });
  await open(page);
  await page.locator('[data-bl-row="83"]').press('Enter');
  await page.locator('#bg-delete').click();
  await toast(page, 'Ошибка предпросмотра');
  const save = page.locator('#modal [data-save]');
  await expect(save).not.toHaveText('Удалить');
  await page.locator('#bg-delete').click();
  await expect(save).toHaveText('Удалить');
  await save.click();
  await expect(save).toHaveCount(0);
  expect(writes).toEqual([['DELETE', '?version=5&preview=1'], ['DELETE', '?version=5&preview=1'], ['DELETE', '?version=5']]);
});

test('диапазон, сортировка и догрузка не теряют первую страницу при ошибке', async ({ page }) => {
  await page.route(list, route => {
    const query = new URL(route.request().url()).searchParams;
    const rows = query.get('offset') === '1' ? [{ ...block, id: 84, title: 'Другой' }] : [block];
    return route.fulfill({ json: { rows, total: 2 } });
  });
  await open(page);
  const more = page.locator('#bl-more');
  await expect(more).toBeVisible();
  await page.route(list, route => fail(route, 'Сбой страницы'), { times: 1 });
  await more.click();
  await toast(page, 'Сбой страницы');
  await expect(page.locator('[data-bl-row]')).toHaveCount(1);
  await more.click();
  await expect(page.locator('[data-bl-row]')).toHaveCount(2);
  const change = async action => {
    const [res] = await Promise.all([page.waitForResponse(list), action()]);
    return new URL(res.url()).searchParams;
  };
  const sort = page.locator('[data-bl-sort=title]');
  const first = await change(() => sort.click());
  const second = await change(() => sort.click());
  expect(second.get('dir')).not.toBe(first.get('dir'));
  const mode = page.locator('#pd-mode');
  expect((await change(() => mode.selectOption('all'))).has('first')).toBe(false);
  await change(() => mode.selectOption('custom'));
  const start = page.locator('#pd-first');
  const end = page.locator('#pd-last');
  expect((await change(() => start.fill('2030-01-04'))).get('last')).toBe('2030-01-04');
  expect((await change(() => end.fill('2030-01-03'))).get('last')).toBe('2030-01-04');
  await toast(page, 'Конец периода раньше начала');
  await page.locator('#view-stays summary').filter({ hasText: 'Категории' }).click();
  const cat = page.locator('[data-pk-cat]').first();
  const id = await cat.getAttribute('data-pk-cat');
  expect((await change(() => cat.check())).get('category_ids')).toBe(id);
});

test('сетка предупреждает о выходе за даты и очищает только выделение', async ({ page }) => {
  await page.route(list, route => fail(route, 'Блоки недоступны'));
  await open(page);
  await expect(page.locator('#bl-result')).toContainText('Блоки недоступны');
  await page.locator('#bl-new').click();
  await page.locator('#bg-clear').click();
  await toast(page, 'Выделите клетки');
  const cell = page.locator('td[data-bg-c]').first();
  await cell.click();
  await page.locator('#bg-set').click();
  await expect(cell).toHaveClass(/dirty/);
  await page.locator('#bg-clear').click();
  await expect(cell).not.toHaveClass(/dirty/);
  await page.locator('#bg-fill-from').fill('2001-01-01');
  await page.locator('#bg-fill-to').fill('2001-01-02');
  await page.locator('#bg-fill').click();
  await toast(page, 'Ночи вне блока');
});

test('просмотр блока без редактирования не показывает команды записи', async ({ page }) => {
  await page.route(list, r => r.fulfill({ json: { rows: [block], total: 1 } }));
  await page.route('**/api/stays/blocks/83', r => r.fulfill({ json: block }));
  await open(page, 'sluzhba');
  await page.locator('[data-bl-row="83"]').press('Space');
  await expect(page.locator('#bg-title')).toBeDisabled();
  await expect(page.locator('#bg-delete, #modal [data-save]')).toHaveCount(0);
  await page.locator('#modal [data-close]').click();
  await expect(page.locator('#bg-title')).toHaveCount(0);
});

test('правка после предпросмотра удаления возвращает карточку к сохранению', async ({ page }) => {
  await page.route(list, r => r.fulfill({ json: { rows: [block], total: 1 } }));
  await page.route('**/api/stays/blocks/83', r => r.fulfill({ json: block }));
  await page.route('**/api/stays/blocks/83?*', r => r.fulfill({ json: { diff: {} } }));
  await open(page);
  await page.locator('[data-bl-row="83"]').click();
  await page.locator('#bg-delete').click();
  await expect(page.locator('#modal [data-save]')).toHaveText('Удалить');
  await page.locator('#bg-title').fill('Новая группа');
  await expect(page.locator('#modal [data-save]')).toHaveText('Сохранить');
});
