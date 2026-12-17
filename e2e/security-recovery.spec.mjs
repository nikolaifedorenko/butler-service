import { expect, test } from './fixtures.mjs';

test('приглашение очищает адрес и не отправляет код до явного запроса', async ({ page }) => {
  const sends = [];
  await page.route('**/api/auth/invitations/send-code', route => {
    sends.push(route.request().postDataJSON());
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto('/#invite=synthetic');
  const button = page.getByRole('button', { name: 'Получить код' });
  await expect(button).toBeVisible();
  expect(new URL(page.url()).hash).toBe('');
  expect(sends).toEqual([]);
  await button.click();
  await expect.poll(() => sends).toEqual([{ token: 'synthetic' }]);
});

for (const scenario of ['invite', 'recover', 'email']) {
  test('явное подтверждение ' + scenario, async ({ page }) => {
    const path = { invite: 'invitations/activate', recover: 'recovery/complete', email: 'contacts/verify-email' }[scenario];
    await page.route('**/api/auth/' + path, r => r.fulfill({ json: { ok: true } }));
    await page.goto('/#' + scenario + '=synthetic');
    const form = page.locator('#security-entry form');
    await expect(form).toBeVisible();
    if (scenario === 'invite') await form.locator('[autocomplete=one-time-code]').fill('12345678');
    const sent = page.waitForRequest('**/api/auth/' + path);
    await form.locator('button[type=submit]').click();
    expect((await sent).postDataJSON()).toEqual(scenario === 'invite'
      ? { token: 'synthetic', code: '12345678' } : { token: 'synthetic' });
  });
}
