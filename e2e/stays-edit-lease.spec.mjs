import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test('карточка показывает редактора брони и освобождает правку после отмены и сохранения', async ({ page, browser, baseURL }) => {
  test.setTimeout(60_000);
  const second = await browser.newContext({ baseURL });
  try {
    const colleague = await second.newPage();
    // Каждый вход сдвигает общие тестовые часы одноразовых кодов.
    await login(page, 'admin');
    await login(colleague, 'gromova');
    const reservation = await page.evaluate(async () => {
      const { api, todayISO } = await import('/static/js/core.js');
      const { staysAddDays, staysFund } = await import('/static/js/modules/stays.js');
      const { categories, units } = await staysFund();
      const category = categories.find(c => units.some(u => u.category_id === c.id && u.active));
      const { result } = await api('/api/stays/reservations', { method: 'POST', body: {
        category_id: category.id, number: `EDIT-${Date.now()}`,
        check_in: staysAddDays(todayISO(), 80), check_out: staysAddDays(todayISO(), 82),
      } });
      return result;
    });
    await Promise.all([page, colleague].map(async tab => {
      await tab.evaluate(() => window.navigate('stays'));
      await tab.locator('#view-stays [data-stab=bookings]').click();
      await tab.locator('#bk-period').selectOption('custom');
      await tab.locator('#bk-first').fill(reservation.check_in);
    }));
    const openCard = tab => tab.locator(`[data-bk-row="${reservation.id}"]`).click();
    const card = tab => tab.getByRole('dialog', { name: `Бронь ${reservation.number}` });
    const edit = tab => card(tab).getByRole('button', { name: 'Изменить', exact: true });
    const transfer = tab => card(tab).getByRole('button', { name: 'Перенести', exact: true });
    const editor = tab => tab.locator('#rf-note');
    const lease = `/api/stays/reservations/${reservation.id}/edit-lease`;
    const ownerName = async tab => tab.evaluate(async () => {
      const { api } = await import('/static/js/core.js');
      return (await api('/api/auth/me')).user.name;
    });
    const [adminName, colleagueName] = await Promise.all([ownerName(page), ownerName(colleague)]);

    await Promise.all([page, colleague].map(async tab => {
      const status = tab.waitForResponse(r => r.url().endsWith(lease) && r.request().method() === 'GET');
      await openCard(tab);
      expect(await (await status).json()).toEqual({ editor: null });
    }));
    await expect(edit(colleague)).toBeEnabled();
    await edit(page).click();
    await expect(editor(page)).toBeVisible();

    await edit(colleague).click();
    await expect(card(colleague).getByRole('status')).toContainText(adminName);
    await expect(edit(colleague)).toBeDisabled();
    await expect(transfer(colleague)).toBeDisabled();
    await expect(card(colleague).getByRole('heading', { name: 'История изменений' })).toBeVisible();

    await page.getByRole('button', { name: 'Отмена', exact: true }).click();
    await expect(edit(colleague)).toBeEnabled({ timeout: 12_000 });
    await transfer(colleague).click();
    await expect(colleague.getByRole('dialog', { name: `Перенести бронь ${reservation.number}` })).toBeVisible();

    await openCard(page);
    await expect(card(page).getByRole('status')).toContainText(colleagueName);
    await expect(edit(page)).toBeDisabled();
    await colleague.getByRole('button', { name: 'Отмена', exact: true }).click();
    await expect(edit(page)).toBeEnabled({ timeout: 12_000 });

    await edit(page).click();
    const note = 'Оператор проверил и сохранил бронь';
    await editor(page).fill(note);
    await page.getByRole('button', { name: 'Проверить', exact: true }).click();
    await expect(page.getByText('Что изменится', { exact: true })).toBeVisible();
    await openCard(colleague);
    await expect(edit(colleague)).toBeDisabled();

    await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
    await expect(editor(page)).toBeHidden();
    await expect(edit(colleague)).toBeEnabled({ timeout: 12_000 });
    const acquired = colleague.waitForResponse(r => r.url().endsWith(lease) && r.request().method() === 'POST');
    await edit(colleague).click();
    await expect(editor(colleague)).toHaveValue(note);
    const { token } = await (await acquired).json();
    await colleague.evaluate(async ({ path, token }) => {
      const { api } = await import('/static/js/core.js');
      await api(path, { method: 'DELETE', body: { token } });
    }, { path: lease, token });
    const draft = 'Несохранённый текст второго оператора';
    await editor(colleague).fill(draft);
    await colleague.getByRole('button', { name: 'Сохранить', exact: true }).click();
    await expect(card(colleague).getByRole('alert')).toContainText('Время редактирования истекло');
    await expect(editor(colleague)).toHaveValue(draft);
    await colleague.getByRole('button', { name: 'Отмена', exact: true }).click();
  } finally {
    await second.close();
  }
});
