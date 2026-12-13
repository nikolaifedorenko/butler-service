import { expect, test } from './fixtures.mjs';
import { click, prepare } from './visits.mjs';

const first = '2026-12-12';
const initial = { detail: 'Номер у лифта', visit: first, plan: 'Завтрак', vip: true, contact: 'При заселении' };
const definitions = [
  { code: 'detail', kind: 'text', title: 'Запрос' },
  { code: 'visit', kind: 'date', title: 'Посещение' },
  { code: 'plan', kind: 'choice', title: 'Питание', choices: ['Завтрак', 'Обед'] },
  { code: 'vip', kind: 'bool', title: 'Приоритетный' },
  { code: 'contact', kind: 'text', title: 'Связаться' },
];

async function editor(page, reservation, fields = initial) {
  await prepare(page);
  const target = reservation ? 'reservation' : 'guest';
  await page.route('**/api/stays/fund', async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), fields: definitions.map(f => ({ ...f, target })) } });
  });
  const url = reservation ? '**/api/stays/reservations/801' : '**/api/stays/guests/801';
  const record = reservation ? { category_id: 1, check_in: first, check_out: '2026-12-13', occupants: [],
    segments: [], moves: [], logistics: [], companions: [] } : { last_name: 'Леснов', preferences: {}, special_dates: [], revision: 1 };
  await page.route(url + '/edit-lease', r => r.fulfill({ json: { token: 'test-lease' } }));
  await page.route(url, r => r.fulfill({ json: { ...record, fields, id: 801 } }));
  await page.route(url + '?preview=1', r => r.fulfill({ json: { diff: {}, result: {} } }));
  await page.evaluate(async reservation => {
    const forms = await import('/static/js/modules/stays_forms.js');
    if (reservation) await forms.openReservationForm(801);
    else await forms.openGuestForm(801);
  }, reservation);
  return url;
}

for (const reservation of [true, false]) {
  test('очистка полей, сохранение флага «нет» и неизменённого текста — ' + (reservation ? 'бронь' : 'гость'), async ({ page }) => {
    const url = await editor(page, reservation);
    const field = code => page.locator('[data-' + (reservation ? 'rf' : 'gf') + '-field=' + code + ']');
    await field('detail').clear();
    await field('visit').clear();
    await field('plan').selectOption('');
    await field('vip').uncheck();
    const expected = { vip: false, contact: initial.contact };
    const [check] = await Promise.all([page.waitForRequest(url + '?preview=1'), click(page, '#rf-preview')]);
    await expect(page.locator('#rf-preview-out')).toContainText('не меняются');
    expect(check.postDataJSON().fields).toEqual(expected);
    const [save] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
    expect(save.postDataJSON().fields).toEqual(expected);
    await expect(page.locator('#modal')).toBeHidden();
  });
}

test('исчезнувший из справочника вариант не стирается при правке другого поля', async ({ page }) => {
  const fields = { ...initial, plan: 'Индивидуальный' };
  const url = await editor(page, false, fields);
  await page.locator('[data-gf-field=contact]').fill('По телефону');
  const [req] = await Promise.all([page.waitForRequest(url + '?preview=1'), click(page, '#rf-preview')]);
  expect(req.postDataJSON().fields).toEqual({ ...fields, contact: 'По телефону' });
});
