import { expect, test } from './fixtures.mjs';
import { click, fail, prepare, toast } from './visits.mjs';

test.beforeEach(async ({ page }) => {
  await prepare(page);
  const data = await (await page.request.get('/api/stays/fund')).json();
  data.staff = [{ id: 902, name: 'Батлер', position: 'Батлер' }];
  data.vip_codes = [{ id: 903, code: '99', title: 'Почётный', factor: 1, sort_order: 1 }];
  data.fields = [{ id: 904, code: 'meal', title: 'Питание', target: 'guest', kind: 'text', choices: [] }];
  data.labels = [{ id: 905, title: 'Заезд', color: '#abcdef' }];
  await page.route('**/api/stays/fund', r => r.fulfill({ json: data }));
});

test('сопровождение восстанавливает флажок при отказе и показывает правила узла', async ({ page }) => {
  await page.route('**/api/stays/fund/snapshot?*', r => r.fulfill({ json: { groups: [{ title: 'Виллы', escorted: true }], categories: [] } }));
  await page.goto('/#/settings/stays_escort');
  await expect(page.locator('[data-rules-groups]')).toContainText('Виллы');
  for (const [selector, url] of [['[data-escort="902"]', 'escorts/902'], ['#se-seed', 'escorts/seed'],
    ['#se-save', 'settings'], ['[data-code-arch="903"]', 'vip-codes/903/archive']]) {
    await page.route('**/api/stays/' + url, r => fail(r, 'Отказ ' + url));
    await click(page, selector);
    await toast(page, 'Отказ ' + url);
  }
  await expect(page.locator('[data-escort="902"]')).not.toBeChecked();
  await click(page, '[data-code-edit="903"]');
  await expect(page.locator('#vc-code')).toHaveValue('99');
  await click(page, '#modal [data-close]');
  await click(page, '#se-to-fund');
  await expect(page).toHaveURL(/settings\/stays_fund/);
});

for (const [screen, kind, name] of [['fields', 'fl', 'Питание'], ['labels', 'lb', 'Заезд']]) {
  test('изменение и отмена удаления — ' + name, async ({ page }) => {
    await page.goto('/#/settings/stays_' + screen);
    await click(page, '[data-' + kind + '-edit]');
    await expect(page.locator('#modal')).toContainText(name);
    await click(page, '#modal [data-close]');
    await click(page, '[data-' + kind + '-del]');
    await click(page, '#modal [data-no]');
    await expect(page.locator('#st-body')).toContainText(name);
  });
}
