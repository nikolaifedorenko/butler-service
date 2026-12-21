/* Экраны шахматки в Настройках: сопровождение, поля, метки, фонд и категории (шаг 6д-4). */
import { expect, test } from './fixtures.mjs';
import { login, watchErrors } from './helpers.mjs';

const open = (page, view) => page.evaluate(v => window.navigate(v), view);

async function openScreen(page, id) {
  await open(page, 'settings');
  const view = page.locator('#view-settings');
  await view.locator(`[data-st=${id}]`).click();
  return view;
}

test('«Сопровождение»: коды, нагрузка, дата правил', async ({ page }) => {
  const errors = watchErrors(page);
  await login(page, 'admin');
  const view = await openScreen(page, 'stays_escort');
  await expect(view.locator('#se-codes-table')).toBeVisible();
  await expect(view.locator('#se-special')).toBeVisible();
  await view.locator('#se-code-add').click();
  const modal = page.locator('#modal');
  await expect(modal.locator('#vc-code')).toBeVisible();
  await modal.locator('[data-close]').click();
  await expect(modal.locator('#vc-code')).toHaveCount(0);
  await view.locator('#se-date').fill('1990-01-01');
  await expect(view.locator('[data-rules-missing]')).toBeVisible();
  await view.locator('#se-date').fill(new Date().toISOString().slice(0, 10));
  await expect(view.locator('[data-rules-cats]')).toBeVisible();
  expect(errors).toEqual([]);
});

test('«Поля» и «Метки»: формы открываются и закрываются', async ({ page }) => {
  const errors = watchErrors(page);
  await login(page, 'admin');
  let view = await openScreen(page, 'stays_fields');
  await view.locator('#sfl-add').click();
  const modal = page.locator('#modal');
  await expect(modal.locator('#sfl-kind')).toBeVisible();
  await modal.locator('[data-close]').click();
  view = await openScreen(page, 'stays_labels');
  await view.locator('#slb-add').click();
  await expect(modal.locator('#slb-color')).toBeVisible();
  await modal.locator('[data-close]').click();
  expect(errors).toEqual([]);
});

test('«Фонд и категории»: дерево, вкладки, справочник флагов, окно загрузки', async ({ page }) => {
  const errors = watchErrors(page);
  await login(page, 'admin');
  const view = await openScreen(page, 'stays_fund');
  await view.locator('[data-fund-tab=tree]').click();
  await view.locator('#fund-tools > summary').click();
  await expect(view.locator('[data-fund-node]').nth(5)).toBeVisible();
  await expect(view.locator('#fund-history [data-fund-ver]').first()).toBeVisible();
  for (const tab of ['features', 'directories', 'units', 'tree']) {
    await view.locator(`[data-fund-tab=${tab}]`).click();
    await expect(view.locator(`[data-fund-tab=${tab}]`)).toHaveClass(/active/);
  }
  await view.locator('[data-fund-node]').nth(1).click();
  await expect(view.locator('[data-fund-node]').nth(1)).toHaveClass(/active/);
  const modal = page.locator('#modal');
  await view.locator('#fund-flags-dict').click();
  await expect(modal).toContainText('Флаги объектов');
  await modal.locator('[data-close]').click();
  await view.locator('[data-fund-tab=excel]').click();
  await expect(view.locator('#fu-mode')).toBeVisible();
  await view.locator('#fu-mode').selectOption('reset');
  await expect(view.locator('#fu-reset')).toBeVisible();
  await expect(view.locator('#fu-go')).toHaveText('Проверить');
  await view.locator('[data-fund-tab=home]').click();
  expect(errors).toEqual([]);
});

test('правка из старого черновика сохраняет ввод при отказе сервера', async ({ page }) => {
  test.setTimeout(60_000);
  await login(page, 'admin');
  const create = (day, previous) => page.evaluate(async ({ day, previous }) => {
    const { api } = await import('/static/js/core.js');
    if (previous) await api(`/api/stays/fund/versions/${previous.id}?rev=${previous.rev}`, { method: 'DELETE' });
    return api('/api/stays/fund/draft', { method: 'POST', body: { valid_from: day } });
  }, { day, previous });
  const original = await create('2094-04-01');
  let current = original;
  try {
    const view = await openScreen(page, 'stays_fund');
    await view.locator('[data-fund-tab=units]').click();
    await view.locator('[data-fund-relabel]').first().click();
    const modal = page.locator('#modal');
    const typed = 'Введённый новый номер';
    await modal.locator('#fu-label').fill(typed);
    current = await create('2094-05-01', original);
    expect(current.rev).toBe(original.rev);
    const saved = page.waitForResponse(r => r.url().includes('/api/stays/fund/draft/units/') && r.request().method() === 'PUT');
    await modal.getByRole('button', { name: 'Сохранить', exact: true }).click();
    const response = await saved;
    expect(response.request().postDataJSON().draft_id).toBe(original.id);
    expect(response.status()).toBe(409);
    await expect(modal.locator('#fu-label')).toHaveValue(typed);
    await expect(modal.getByRole('alert')).toContainText('Черновик изменился или закрыт');
    await expect(modal.getByRole('button', { name: 'Сохранить', exact: true })).toBeDisabled();
    await expect(view.locator('#fund-draft-bar')).toContainText('01.05.2094');
  } finally {
    await page.evaluate(async ({ id }) => {
      const { api } = await import('/static/js/core.js');
      const { version } = await api(`/api/stays/fund/snapshot?version_id=${id}`);
      await api(`/api/stays/fund/versions/${id}?rev=${version.rev}`, { method: 'DELETE' });
    }, current);
  }
});
