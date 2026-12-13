import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const calendar = page => page.locator('#view-guestevents');
const fixtureDate = '2026-11-26';

async function calendarEvent(page, reservationId) {
  await page.route(url => url.pathname === '/api/stays/guest-events', route => route.fulfill({ json: {
    month: '2026-11-01', today: fixtureDate, filters: { guest_details: true, vip_codes: [] },
    events: [{ id: 'birthday:1', date: fixtureDate, title: 'День рождения', kind: 'birthday',
      people: [{ guest_id: 1, name: 'Орлова Анна', status: 'none', reservation_id: reservationId }] }],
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

test('форма задачи сохраняет карточку гостя открытой', async ({ page }) => {
  await login(page, 'admin');
  await calendarEvent(page);
  await calendar(page).getByRole('button', { name: 'Орлова Анна', exact: true }).click();
  const drawer = page.locator('#drawer');
  const button = drawer.getByRole('button', { name: 'Поставить задачу' });
  await button.click();
  const form = page.getByRole('dialog', { name: 'Новая задача', exact: true });
  await expect(form).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(button).toBeFocused();
});

test('форма задачи из брони открывается поверх её карточки и возвращает фокус', async ({ page }) => {
  await login(page, 'admin');
  const booking = await page.evaluate(async () => {
    const { api, todayISO } = await import('/static/js/core.js');
    const first = todayISO().slice(0, 7) + '-01';
    const result = await api('/api/stays/bookings?' + new URLSearchParams({
      first, last: todayISO(), limit: '1',
    }));
    return result.rows[0];
  });
  expect(booking?.id).toBeTruthy();
  await calendarEvent(page, booking.id);
  await calendar(page).getByRole('button', { name: 'Открыть бронь гостя Орлова Анна' }).click();
  const cardTitle = 'Бронь ' + booking.number;
  const card = page.getByRole('dialog', { name: cardTitle, exact: true });
  const button = card.getByRole('button', { name: 'Поставить задачу' });
  await button.click();
  const form = page.getByRole('dialog', { name: 'Новая задача', exact: true });
  await expect(form.getByText(cardTitle, { exact: false })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(button).toBeFocused();
});

test('ссылка из задачи возвращает к сохранённой дате события', async ({ page }) => {
  await login(page, 'admin');
  const eventDate = '2027-02-13';
  const taskTitle = 'Согласовать поздравление на 13 февраля ' + Date.now();
  const created = await page.evaluate(async ({ eventDate, taskTitle }) => {
    const { api } = await import('/static/js/core.js');
    const [assignee] = await api('/api/tasks/assignees');
    return api('/api/tasks', { method: 'POST', body: {
      title: taskTitle, assignee_id: assignee.id, due_at: eventDate + 'T18:00',
      source: { kind: 'event', guest_id: 1, event_date: eventDate },
    } });
  }, { eventDate, taskTitle });
  await page.route(url => url.pathname === '/api/stays/guest-events', route => route.fulfill({ json: {
    month: new URL(route.request().url()).searchParams.get('month'), today: fixtureDate,
    filters: { guest_details: true, vip_codes: [] }, events: [],
  } }));
  await page.locator('#sidenav [data-view=tasks]').click();
  await page.locator(`[data-team-task="${created.id}"]`).click();
  const panel = page.getByRole('dialog', { name: taskTitle, exact: true });
  const link = panel.getByRole('button', { name: /^Событие/ });
  const comment = panel.getByLabel('Комментарий');
  await comment.fill('Проверить время вручения');
  await link.click();
  await expect(comment).toHaveValue('Проверить время вручения');
  await expect(panel.getByRole('alert')).toContainText('Сохраните комментарий');
  await comment.fill('');
  const requested = page.waitForRequest(req => new URL(req.url()).pathname === '/api/stays/guest-events');
  await link.click();
  expect(new URL((await requested).url()).searchParams.get('month')).toBe('2027-02-01');
  await expect(calendar(page).locator(`[data-ge-date="${eventDate}"]`)).toHaveAttribute('aria-pressed', 'true');
});

test.describe('Календарь вне кеша приложения', () => {
  test.use({ serviceWorkers: 'block' });

  test('при отказе задач после перехода по ссылке карточка гостя доступна и сохраняет фокус', async ({ page }) => {
    await login(page, 'admin');
    await page.route('**/static/js/modules/tasks.js', r => r.abort('failed'));
    await page.goto('/?task=37');
    await expect(page.locator('#toast-host')).toContainText('Не удалось открыть задачу');
    await calendarEvent(page);
    await calendar(page).getByRole('button', { name: 'Орлова Анна', exact: true }).click();
    const button = page.locator('#drawer').getByRole('button', { name: 'Поставить задачу' });
    await button.press('Enter');
    await expect(page.locator('#toast-host')).toContainText('Не удалось открыть форму задачи');
    await expect(button).toBeFocused();
    await expect(page.locator('#task-create-form')).toHaveCount(0);
  });

  test('при сбое загрузки модуля задач календарь сообщает об ошибке и остаётся доступным', async ({ page }) => {
    await page.route('**/static/js/modules/tasks.js', r => r.abort('failed'));
    await login(page, 'admin');
    await calendarEvent(page);
    const button = calendar(page).getByRole('button', { name: 'Поставить задачу' });
    await button.click();
    await expect(page.locator('#toast-host')).toContainText('Не удалось открыть форму задачи');
    await expect(button).toBeFocused();
    await expect(page.locator('#task-create-form')).toHaveCount(0);
  });
});
