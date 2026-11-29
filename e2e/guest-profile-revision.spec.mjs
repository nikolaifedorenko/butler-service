import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

test('правка из старой карточки гостя остаётся в форме после конфликта', async ({ page }) => {
  await login(page, 'admin');
  const { cookies } = await page.context().storageState();
  const headers = { 'X-CSRF-Token': cookies.find(cookie => cookie.name === 'tt_csrf').value };
  const created = await page.request.post('/api/stays/guests', {
    headers, data: { last_name: 'Проверка редакции', note: 'Исходная заметка' },
  });
  await expect(created).toBeOK();
  const guest = await created.json();
  const path = `/api/stays/guests/${guest.id}`;
  await page.evaluate(async id => {
    const { openGuestForm } = await import('/static/js/modules/stays_forms.js');
    await openGuestForm(id);
  }, guest.id);
  const form = page.locator('#modal');
  const note = form.locator('#gf-note');
  await expect(note).toHaveValue('Исходная заметка');
  await note.fill('Моя несохранённая правка');

  await expect(await page.request.put(path, {
    headers, data: { last_name: guest.last_name, note: 'Сохранено в другой вкладке' },
  })).toBeOK();

  const saving = page.waitForResponse(response => response.url().endsWith(path) &&
    response.request().method() === 'PUT');
  await form.getByRole('button', { name: 'Сохранить', exact: true }).click();
  const conflict = await saving;
  expect(conflict.status()).toBe(409);
  expect(conflict.request().postDataJSON().revision).toBe(guest.revision);
  await expect(note).toHaveValue('Моя несохранённая правка');
  const warning = form.getByRole('alert');
  await expect(warning).toContainText('Профиль гостя уже изменился');
  await expect(warning).toBeInViewport();
  const stored = await page.request.get(path);
  expect((await stored.json()).note).toBe('Сохранено в другой вкладке');
});
