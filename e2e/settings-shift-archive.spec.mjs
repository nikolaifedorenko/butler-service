import { randomUUID } from 'node:crypto';
import { expect, test } from './fixtures.mjs';
import { DEMO_PASSWORD, login, apiLogin } from './helpers.mjs';

async function openShifts(page) {
  await page.evaluate(() => window.navigate('settings'));
  await page.locator('#st-nav [data-st=shifts]').click();
  return page.locator('#st-body');
}

test('архив смен открывается и восстанавливает записи без доступа к справочнику сотрудников', async ({ page, request }) => {
  await request.get('/');
  await expect(await apiLogin(request, 'admin')).toBeOK();
  const { cookies } = await request.storageState();
  const headers = { 'X-CSRF-Token': cookies.find(cookie => cookie.name === 'tt_csrf').value };
  const suffix = randomUUID().slice(0, 8);
  const name = `Архивная смена ${suffix}`;
  const username = `archive_${suffix}`;
  const roleResponse = await request.post('/api/access/roles', {
    headers, data: { title: `Редактор смен ${suffix}`, rank: 44, max_assignable_rank: 10 },
  });
  await expect(roleResponse).toBeOK();
  const { role } = await roleResponse.json();
  await expect(await request.put(`/api/access/roles/${role}`, {
    headers, data: { grants: { 'settings.view': 'allow', 'settings.edit': 'allow' } },
  })).toBeOK();
  const employeeResponse = await request.post('/api/employees', {
    headers, data: { full_name: `Редактор Смен ${suffix}`, position: 'Батлер',
      schedule_group: 'Смена 1', role, username },
  });
  await expect(employeeResponse).toBeOK();
  const { id: employeeId } = await employeeResponse.json();
  try {
    const shiftResponse = await request.post('/api/shift-types', {
      headers, data: { code: `ARC_${suffix.toUpperCase()}`, name, kind: 'work',
        start_time: '08:00', end_time: '17:00', is_working: true, counts_as_worked: true },
    });
    await expect(shiftResponse).toBeOK();
    const { id } = await shiftResponse.json();
    await expect(await request.delete(`/api/shift-types/${id}`, { headers })).toBeOK();

    const invitation = await request.post('/api/auth/invitations', {
      headers, data: { employee_id: employeeId, personal: true, identity_checked: true },
    });
    await expect(invitation).toBeOK();
    const { token, code } = await invitation.json();
    await expect(await request.post('/api/auth/invitations/activate', {
      headers, data: { token, code, password: DEMO_PASSWORD },
    })).toBeOK();
    await login(page, username);
    expect((await page.request.get('/api/employees')).status()).toBe(403);
    const view = await openShifts(page);
    await view.getByRole('button', { name: /^Архив/ }).click();
    const shift = view.getByRole('row').filter({ hasText: name });
    await expect(shift).toBeVisible();
    await shift.getByRole('button', { name: 'Вернуть' }).click();
    await expect(shift).toHaveCount(0);
    await view.getByRole('button', { name: /^Смены/ }).click();
    await expect(shift).toBeVisible();
  } finally {
    await expect(await request.post(`/api/employees/${employeeId}/delete`, { headers })).toBeOK();
  }
});

test('ошибка загрузки архива отличается от пустого архива и допускает повтор', async ({ page }) => {
  await login(page, 'admin');
  const archiveRequest = '**/api/shift-types?include_archived=true';
  let fail = true;
  await page.route(archiveRequest, route => fail
    ? route.fulfill({ status: 503, json: { detail: 'Архив недоступен' } })
    : route.fulfill({ json: [] }));
  const view = await openShifts(page);
  await view.getByRole('button', { name: /^Архив/ }).click();
  await expect(view.getByText('Архив недоступен', { exact: true })).toBeVisible({ timeout: 5000 });
  await expect(view.getByText('Пусто', { exact: true })).toHaveCount(0);
  fail = false;
  await view.getByRole('button', { name: 'Повторить' }).click();
  await expect(view.getByText('Пусто', { exact: true })).toBeVisible();
});
