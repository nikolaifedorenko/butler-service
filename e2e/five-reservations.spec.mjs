import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
});

const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });

const edit = (page, name, card) => page.evaluate(async ([fn, data]) => {
  const forms = await import('/static/js/modules/stays_forms.js');
  await forms[fn](data);
}, [name, card]);

test('при смене запроса сразу исчезает устаревший гость, ошибка поиска допускает повтор', async ({ page }) => {
  await edit(page, 'openReservationForm');
  const q = page.locator('#rf-guest-q');
  const result = page.locator('#rf-guest-res');
  await page.route('**/api/stays/guests?details=1&*', route => {
    const name = new URL(route.request().url()).searchParams.get('q');
    return name === 'Сбой' ? fail(route, 'Поиск недоступен') : route.fulfill({ json: [{ id: 54, short: name }] });
  });
  await q.fill('Первый');
  await expect(result).toContainText('Первый');
  await q.fill('Сбой');
  await expect(result).toContainText('Поиск недоступен');
  await expect(result).not.toContainText('Первый');
  await q.fill('Другой');
  await expect(result).toContainText('Другой');
  await q.clear();
  await expect(result).toBeEmpty();
});

test('поздний ответ не подменяет гостя в форме брони', async ({ page }) => {
  await edit(page, 'openReservationForm');
  const gate = Promise.withResolvers();
  const q = page.locator('#rf-guest-q');
  await page.route('**/api/stays/guests?details=1&*', async route => {
    const name = new URL(route.request().url()).searchParams.get('q');
    if (name === 'old') await gate.promise;
    await route.fulfill({ json: [{ id: 12, short: name }] });
  });
  const item = page.locator('#rf-guest-res button');
  await Promise.all([page.waitForRequest('**/api/stays/guests?*q=old'), q.fill('old')]);
  try {
    await q.fill('new');
    await expect(item).toContainText('new');
  } finally {
    const response = page.waitForResponse('**/api/stays/guests?*q=old');
    gate.resolve();
    await (await response).finished();
  }
  await item.click();
  await expect(page.locator('#rf-occupants')).toContainText('new');
});

test('добавление гостя, сроки проживания, логистика и сопровождающие в предпросмотре', async ({ page }) => {
  await edit(page, 'openReservationForm');
  const el = s => page.locator(s);
  await el('#rf-new-add').click();
  await toast(page, 'Укажите фамилию');
  await el('#rf-new-last').fill(' Тестов ');
  await el('#rf-new-special').check();
  const url = '**/api/stays/guests';
  await page.route(url, route => route.fulfill({ json: { id: 121, last_name: 'Тестов' } }));
  await page.route(url, route => fail(route, 'Ошибка гостя'), { times: 1 });
  await el('#rf-new-add').click();
  await toast(page, 'Ошибка гостя');
  const [guest] = await Promise.all([page.waitForRequest(url), el('#rf-new-add').click()]);
  expect(guest.postDataJSON()).toEqual({ last_name: 'Тестов', special: true });
  await el('[data-occ-role]').selectOption('guest');
  await el('[data-occ-role]').selectOption('main');
  await el('[data-occ-from]').fill('2027-01-03');
  await el('[data-occ-to]').fill('2027-01-05');
  for (const [add, del] of [['log', 'lg'], ['comp', 'cp']]) {
    await el('#rf-' + add + '-add').click();
    await el('[data-' + del + '-del]').click();
    await el('#rf-' + add + '-add').click();
  }
  await el('[data-lg-kind]').selectOption('flight');
  await el('[data-lg-date]').fill('2027-01-03');
  await el('[data-lg-time]').fill('15:30');
  await el('[data-lg-desc]').fill('SU123');
  await el('[data-cp-kind]').selectOption('driver');
  await el('[data-cp-desc]').fill('Водитель');
  const preview = '**/api/stays/reservations?preview=1';
  await page.route(preview, route => route.fulfill({ json: { diff: {} } }));
  const [req] = await Promise.all([page.waitForRequest(preview), el('#rf-preview').click()]);
  expect(req.postDataJSON()).toMatchObject({
    occupants: [{ guest_id: 121, role: 'main', date_from: '2027-01-03', date_to: '2027-01-05' }],
    companions: [{ kind: 'driver', description: 'Водитель' }],
    logistics: [{ kind: 'flight', date: '2027-01-03', time: '15:30', description: 'SU123' }],
  });
});

test('смена статуса учитывает новую дату только после незаезда', async ({ page }) => {
  const url = '**/api/stays/reservations/91/status*';
  await page.route(url, route => route.fulfill({ json: { diff: {} } }));
  for (const status of ['no_show', 'confirmed']) {
    await edit(page, 'openStatusForm', { id: 91, status, version: 7, number: 'Б-1' });
    const date = page.locator('#rs-new-ci');
    if (status === 'no_show') await date.fill('2027-02-05');
    else await expect(date).toBeHidden();
    await page.locator('#rs-status').selectOption('in_house');
    for (const button of ['#rf-preview', '#modal [data-save]']) {
      const [req] = await Promise.all([page.waitForRequest(url), page.locator(button).click()]);
      expect(req.postDataJSON()).toEqual({ version: 7, status: 'in_house', new_check_in: status === 'no_show' ? '2027-02-05' : null });
    }
    await expect(date).toHaveCount(0);
  }
});

test('кандидаты для брони и группы учитывают выбранного гостя', async ({ page }) => {
  await edit(page, 'openCoverageForm', { id: 34, group_id: 78, check_in: '2027-02-02', check_out: '2027-02-03',
    occupants: [{ guest_id: 19, guest: 'Иванов' }], coverage: [{ day: '2027-02-02', butlers: [{ name: 'А' }, { name: 'Б' }] }] });
  const url = '**/api/stays/coverage/candidates?*';
  const employee_id = Number(await page.locator('#cf-b1').inputValue());
  expect(employee_id).toBeGreaterThan(0);
  await page.route(url, route => route.fulfill({ json: [{ employee_id, name: 'Батлер', knows_guest: true, load_after: 1 }] }));
  await page.route(url, route => route.fulfill({ json: [] }), { times: 1 });
  await page.route(url, route => fail(route, 'Ошибка подбора'), { times: 1 });
  const pick = () => page.locator('#cf-cand').click();
  await pick();
  await toast(page, 'Ошибка подбора');
  const [single] = await Promise.all([page.waitForRequest(url), pick()]);
  expect(single.url()).toContain('reservation_id=34');
  await expect(page.locator('#cf-cand-out')).toContainText('свободных на смене нет');
  await page.locator('#cf-group').check();
  await page.locator('[data-cf-guest]').check();
  const [group] = await Promise.all([page.waitForRequest(url), pick()]);
  expect(group.url()).toContain('guest_ids=19&group_id=78');
  await page.locator('[data-pick-emp]').click();
  await expect(page.locator('#cf-b1')).toHaveValue(String(employee_id));
});
