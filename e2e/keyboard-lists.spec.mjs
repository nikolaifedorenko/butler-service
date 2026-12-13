import { expect, test } from './fixtures.mjs';
import { open, prepare, tab } from './visits.mjs';

test.use({ serviceWorkers: 'block' });

test('Сотрудники · Tab открывает доступ к карточке, Escape возвращает фокус на имя', async ({ page }) => {
  await prepare(page);
  await open(page, 'employees');
  const view = page.locator('#view-employees');
  const name = view.locator('[data-card]').first().getByRole('button');
  await view.locator('.table-wrap').focus();
  await page.keyboard.press('Tab');
  await expect(name).toBeFocused({ timeout: 5000 });
  const fullName = await name.innerText();
  for (const key of ['Enter', 'Space']) {
    await page.keyboard.press(key);
    await expect(page.getByRole('dialog', { name: fullName })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(name).toBeFocused();
  }
});

for (const [list, prefix, key] of [['bookings', 'bk', 'check_in'], ['blocks', 'bl', 'start'], ['ooo', 'oo', 'start'], ['guests', 'gl', 'name']]) {
  test(`Списки · сортировка с клавиатуры и направление в заголовке · ${list}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: list === 'guests' || list === 'blocks' ? 'dark' : 'light' });
    await prepare(page);
    if (list === 'guests') await open(page, 'guests');
    else {
      await open(page);
      await tab(page, list);
    }
    const api = list === 'guests' ? 'guests/list' : list;
    const header = page.locator(`[data-${prefix}-sort="${key}"]`);
    await expect(header).toBeVisible();
    const button = header.getByRole('button');
    await expect(button).toBeVisible({ timeout: 5000 });
    await button.focus();
    await page.keyboard.press('Tab');
    await page.keyboard.press('Shift+Tab');
    await expect(button).toBeFocused();
    await expect(button).toHaveCSS('outline-style', 'solid');
    for (const [press, dir] of [['Enter', 'desc'], ['Space', 'asc']]) {
      const [response] = await Promise.all([
        page.waitForResponse(`**/api/stays/${api}?*`),
        page.keyboard.press(press),
      ]);
      expect(Object.fromEntries(new URL(response.url()).searchParams)).toMatchObject({ sort: key, dir });
      await expect(header).toHaveAttribute('aria-sort', dir === 'asc' ? 'ascending' : 'descending');
      await expect(page.locator(`th[data-${prefix}-sort][aria-sort]`)).toHaveCount(1);
      await expect(button).toBeFocused();
    }
  });
}
