import { expect, test } from '@playwright/test';
import { login } from './helpers.mjs';

const calendar = page => page.locator('#view-guestevents');
const fixtureDate = '2026-11-26';

async function calendarEvent(page) {
  await page.route(url => url.pathname === '/api/stays/guest-events', route => route.fulfill({ json: {
    month: '2026-11-01', today: fixtureDate, filters: { guest_details: true, vip_codes: [] },
    events: [{ id: 'birthday:1', date: fixtureDate, title: 'День рождения', kind: 'birthday',
      people: [{ guest_id: 1, name: 'Орлова Анна', status: 'none' }] }],
  } }));
  await page.locator('#sidenav [data-view=guestevents]').click();
  await expect(calendar(page).getByRole('button', { name: 'Орлова Анна', exact: true })).toBeVisible();
}

test('руководитель может открыть форму задачи из события календаря, а Escape возвращает фокус', async ({ page }) => {
  await login(page, 'admin');
  await calendarEvent(page);
  const button = calendar(page).getByRole('button', { name: 'Поставить задачу' });
  await button.click();
  const form = page.getByRole('dialog', { name: 'Новая задача', exact: true });
  await expect(form).toBeVisible();
  await expect(form).toContainText('День рождения');
  await page.keyboard.press('Escape');
  await expect(form).toBeHidden();
  await expect(button).toBeFocused();
});

test('батлер видит событие, а постановка задач требует отдельного права', async ({ page }) => {
  await login(page, 'ivanov');
  await calendarEvent(page);
  await expect(calendar(page).getByRole('button', { name: 'Поставить задачу' })).toHaveCount(0);
});
