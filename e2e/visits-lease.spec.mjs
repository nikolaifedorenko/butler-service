import { expect, test } from './fixtures.mjs';
import { fail, prepare } from './visits.mjs';

const path = '**/api/stays/reservations/482/edit-lease';
async function acquire(page) {
  await prepare(page);
  await page.route(path, r => {
    if (r.request().method() === 'PUT') return fail(r, { edit_lease: true, message: 'Правка передана' }, 409);
    return r.fulfill({ json: r.request().method() === 'POST' ? { token: 'test-lease' } : { ok: true } });
  });
  await page.evaluate(async () => {
    const { acquireReservationEditLease } = await import('/static/js/modules/stays_edit_lease.js');
    const lease = await acquireReservationEditLease(482);
    lease.mount(text => { window.leaseError = text; });
  });
}

test('возврат во вкладку продлевает правку с тем же ключом и показывает конфликт', async ({ page }) => {
  await acquire(page);
  const [req] = await Promise.all([page.waitForRequest(path), page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))]);
  expect(req.method()).toBe('PUT');
  expect(req.postDataJSON()).toEqual({ token: 'test-lease' });
  await expect.poll(() => page.evaluate(() => window.leaseError)).toBe('Правка передана');
});

for (const mode of ['pagehide', 'logout']) {
  test('правка освобождается при ' + mode, async ({ page }) => {
    await acquire(page);
    await page.route('**/api/auth/logout', r => r.continue());
    const [req] = await Promise.all([page.waitForRequest(path), page.evaluate(async action => {
      if (action === 'pagehide') window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }));
      else {
        const { api } = await import('/static/js/core.js');
        await api('/api/auth/logout', { method: 'POST', body: {} });
      }
    }, mode)]);
    expect(req.method()).toBe('DELETE');
    expect(req.postDataJSON()).toEqual({ token: 'test-lease' });
    expect(await page.evaluate(() => window.leaseError)).toContain('Редактирование завершено');
  });
}
