import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

async function settings(page, username = 'admin') {
  await login(page, username);
  await page.evaluate(() => window.navigate('settings'));
  await expect(page.locator('#st-body h2')).toHaveText('Обзор');
}

async function search(page, words) {
  await page.locator('#st-search').click();
  await page.locator('#sp-q').fill(words);
  return page.locator('#sp-res');
}

test('поиск приводит к правилам задач, лимиту опоздания и каналам доставки', async ({ page }) => {
  await settings(page);
  for (const words of ['правила задач', 'кто может ставить задачи']) {
    const result = await search(page, words);
    await expect(result.getByRole('button', { name: /Правила задач/ })).toBeVisible();
    await page.keyboard.press('Enter');
    const rules = page.locator('#view-access [data-t=task-rules]');
    await expect(rules).toHaveAttribute('aria-pressed', 'true');
    await expect(rules).toBeFocused();
  }
  let result = await search(page, 'опоздание');
  await result.getByRole('button', { name: /Лимит опоздания/ }).click();
  await expect(page.locator('#cl-late')).toBeFocused();
  result = await search(page, 'рассылка');
  await result.getByRole('button', { name: /Каналы доставки/ }).click();
  await expect(page.locator('#notify-channels')).toBeFocused();
});

test('предупреждение о ночном обходе открывает службы', async ({ page }) => {
  await settings(page);
  const warning = page.locator('.health li').filter({ hasText: 'канал доставки не настроен' }).first();
  await warning.getByRole('button').click();
  await expect(page.locator('#st-body .seg .active')).toHaveText('Службы');
});

test('обзор старшего батлера предлагает просмотр расчёта и не раскрывает правила задач', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await settings(page, 'gromova');
  await expect(page.locator('#ov-calc')).toHaveText('Посмотреть расчёт');
  const result = await search(page, 'правила задач');
  await expect(result.getByRole('button', { name: /Правила задач/ })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await page.locator('#st-pick').click();
  await expect(page.locator('[data-st-pick=expert]')).toHaveCount(0);
  await page.locator('[data-st-pick=system]').click();
  await page.getByRole('button', { name: 'Режим эксперта (JSON)' }).click();
  await expect(page).toHaveURL(/#\/settings\/expert$/);
});


test('система показывает изменения настроек без ссылки на недоступный журнал', async ({ page }) => {
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const me = await response.json();
    return route.fulfill({ response, json: { ...me, permissions: me.permissions.filter(perm => perm !== 'audit.view') } });
  });
  await page.route('**/api/engine-settings/health', async route => {
    const response = await route.fetch();
    const health = await response.json();
    return route.fulfill({ response, json: { ...health, recent: [{ title: 'Расчёт обновлён' }] } });
  });
  await settings(page);
  await page.locator('#st-nav [data-st=system]').click();
  await expect(page.getByText('Расчёт обновлён')).toBeVisible();
  await expect(page.getByRole('button', { name: /Весь журнал аудита/ })).toHaveCount(0);
});
