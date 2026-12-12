import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './worktime.mjs';

test('запрет отметок меняется при фоновом обновлении, отказ записи разблокирует кнопку', async ({ page }) => {
  await prepare(page, 'ivanov');
  const status = await (await page.request.get('/api/punches/status')).json();
  Object.assign(status, { on_shift: false, punch_in_allowed: false, punch_out_allowed: false });
  await page.route('**/api/punches/status', r => r.fulfill({ json: status }));
  await open(page, 'me');
  const btn = page.locator('#punch-btn');
  const refresh = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(btn).toBeDisabled();
  await expect(btn).toContainText('приход запрещено');
  status.on_shift = true;
  await refresh();
  await expect(btn).toContainText('уход запрещено');
  await expect(btn).toBeDisabled();
  status.punch_out_allowed = true;
  await refresh();
  await expect(btn).toBeEnabled();
  await page.route('**/api/punches', r => fail(r, 'Отказ отметки'));
  await btn.click();
  await toast(page, 'Отказ отметки');
  await expect(btn).toBeEnabled();
  await expect(btn).toContainText('Ушёл с работы');
});

test('учётная запись без сотрудника не запрашивает общий журнал как личную историю', async ({ page }) => {
  await prepare(page, 'ivanov');
  // Статус доступен, но локальная карточка пользователя ещё без привязки.
  const reads = [];
  await page.route('**/api/punches?*', r => { reads.push(r.request().url()); return r.fulfill({ json: [] }); });
  await page.evaluate(() => { window.state.user.employee_id = null; });
  await open(page, 'me');
  await expect(page.locator('#me-history')).toContainText('своих отметок нет');
  expect(reads).toEqual([]);
});

test('описание переработки сохраняет ввод после отказа и обновляет историю', async ({ page }) => {
  await prepare(page, 'ivanov');
  const item = { id: 882, kind: 'OUT', ts: '2026-12-01T19:00:00', source: 'web', note: 'Зал' };
  await page.route('**/api/punches?*', r => r.fulfill({ json: [item] }));
  const url = '**/api/punches/882/note';
  await page.route(url, r => {
    item.note = r.request().postDataJSON().note;
    return r.fulfill({ json: { ok: true } });
  });
  await page.route(url, r => fail(r, 'Отказ описания'), { times: 1 });
  await open(page, 'me');
  await click(page, '[data-note="882"]');
  await expect(page.locator('#ot-note')).toHaveValue('Зал');
  await page.locator('#ot-note').fill('  Банкет  ');
  await click(page, '#modal [data-save]');
  await toast(page, 'Отказ описания');
  await expect(page.locator('#ot-note')).toHaveValue('  Банкет  ');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  expect(req.postDataJSON()).toEqual({ note: 'Банкет' });
  await expect(page.locator('#me-history')).toContainText('Банкет');
});

for (const assigned of [false, true]) {
  test('электрокар в личном кабинете — ' + (assigned ? 'подтверждение перехвата' : 'обычная выдача'), async ({ page }) => {
    await prepare(page, 'gromova');
    const data = await (await page.request.get('/api/cars')).json();
    const car = data.cars.find(c => c.status === 'free');
    data.me = { free_recommended: car.id, held: null, assigned: null };
    await page.route('**/api/cars', r => r.fulfill({ json: data }));
    const url = '**/api/cars/' + car.id + '/take';
    const consent = [];
    let denied = false;
    await page.route(url, r => {
      const { ack_assigned: ack } = r.request().postDataJSON();
      consent.push(ack);
      if (assigned && !ack) return r.fulfill({ status: 409, json: {
        detail: { interception: true, message: 'Закреплён за Ивановым' },
      } });
      if (!denied) { denied = true; return fail(r, 'Ошибка выдачи'); }
      data.me.held = car.id;
      Object.assign(car, { status: 'busy', status_title: 'Занят', has_key: true });
      return r.fulfill({ json: { ok: true } });
    });
    await open(page, 'me');
    const take = async () => {
      await click(page, '#cs-take');
      if (assigned) {
        await expect(page.locator('#modal')).toContainText('Закреплён за Ивановым');
        await click(page, '[data-yes]');
      }
    };
    await take();
    await toast(page, 'Ошибка выдачи');
    await take();
    await expect(page.locator('#car-strip')).toContainText('Вы держите кар №' + car.number);
    expect(consent).toEqual(assigned ? [false, true, false, true] : [false, false]);
    await click(page, '#cs-handover');
    await expect(page.locator('#modal')).toContainText('Передать кар №' + car.number);
    await click(page, '#modal [data-cancel]');
    await click(page, '#cs-return');
    await expect(page.locator('#modal')).toContainText('Возврат кара №' + car.number);
  });
}
