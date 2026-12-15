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

test('совместное проживание разделяет выход из группы и присоединение', async ({ page }) => {
  const candidate = { group_id: 7, check_in: '2027-01-01', check_out: '2027-01-05' };
  await page.route('**/api/stays/reservations/1/cohabit', route => route.fulfill({ json: [
    { ...candidate, reservation_id: 2, main_guest: 'Петров' }, { ...candidate, group_id: 8, reservation_id: 3 }] }));
  const url = '**/api/stays/groups/*?preview=1';
  await page.route(url, route => route.fulfill({ json: { diff: {} } }));
  await edit(page, 'openGroupForm', { id: 1, group_id: 7 });
  await expect(page.locator('#modal')).toContainText('Петров');
  await page.locator('[data-cohabit="3"]').check();
  const preview = async () => {
    const [req] = await Promise.all([page.waitForRequest(url), page.locator('#rf-preview').click()]);
    return [new URL(req.url()).pathname, req.postDataJSON()];
  };
  expect(await preview()).toEqual(['/api/stays/groups/join', { reservation_ids: [1, 3] }]);
  await page.locator('#gr-leave').check();
  expect(await preview()).toEqual(['/api/stays/groups/leave', { reservation_id: 1 }]);
});

const booking = { id: 874, category_id: 1, version: 4, check_in: '2027-03-01', check_out: '2027-03-04',
  occupants: [{ id: 1, guest_id: 312, name: 'Иванов', role: 'main', date_from: '2027-03-01', date_to: '2027-03-04' }],
  segments: [{ category_id: 1, start: '2027-03-01', end: '2027-03-04' }], moves: [],
  logistics: [{ kind: 'flight', description: 'SU52' }], companions: [{ kind: 'driver', description: 'Водитель' }] };
const bookingPath = '**/api/stays/reservations/874';
async function mockBooking(page) {
  await page.route(bookingPath + '/edit-lease', r => r.fulfill({ json: { token: 'fixture' } }));
  await page.route(bookingPath, r => r.fulfill({ json: booking }));
}

test('при ошибке чтения и исчезновении сегмента блокировка брони снимается', async ({ page }) => {
  await mockBooking(page);
  await page.route(bookingPath, r => fail(r, 'Нет брони'), { times: 1 });
  for (const message of ['Нет брони', 'Сегмент брони изменился']) {
    const released = page.waitForRequest(req => req.url().endsWith('/874/edit-lease') && req.method() === 'DELETE');
    await expect(page.evaluate(async () => {
      const forms = await import('/static/js/modules/stays_forms.js');
      await forms.openTransferForm(874, 3);
    })).rejects.toThrow(message);
    expect((await released).postDataJSON()).toEqual({ token: 'fixture' });
  }
});

test('перенос не отправляет отображаемое имя гостя в составе брони', async ({ page }) => {
  await mockBooking(page);
  await page.evaluate(async () => (await import('/static/js/modules/stays_forms.js')).openTransferForm(874, 0));
  const path = bookingPath + '?preview=1';
  await page.route(path, route => route.fulfill({ json: { diff: {} } }));
  const [req] = await Promise.all([page.waitForRequest(path), page.locator('#rf-preview').click()]);
  expect(req.postDataJSON().occupants).toEqual([{ id: 1, guest_id: 312, role: 'main', date_from: '2027-03-01', date_to: '2027-03-04' }]);
});

test('батлер добавляет родственника в свою бронь без повторения прямых связей', async ({ page }) => {
  await mockBooking(page);
  await page.route(bookingPath + '/linked-guests', route => route.fulfill({ json: { partial: false, guests: [
    { guest_id: 313, name: 'Супруга', label: 'жена' }, { guest_id: 314, name: 'Внук', label: 'внук' },
  ] } }));
  await page.evaluate(async () => (await import('/static/js/modules/stays_forms.js')).openReservationForm(874, { mine: true }));
  await expect(page.locator('[data-lg-desc]')).toHaveValue('SU52');
  await expect(page.locator('[data-cp-desc]')).toHaveValue('Водитель');
  await expect(page.locator('#rf-linked option')).toHaveCount(2);
  await page.locator('#rf-linked').selectOption('314');
  await page.locator('#rf-linked-add').click();
  await expect(page.locator('#rf-occupants')).toContainText('Внук');
});

test('предпочтения гостя сохраняют порядок после отмены и ошибок предпросмотра и записи', async ({ page }) => {
  const guest = (await (await page.request.get('/api/stays/guests/list?limit=1')).json()).rows[0];
  const url = '**/api/stays/guests/' + guest.id + '/prefs';
  const prefs = [1, 2].map(ref_id => ({ kind: 'unit', ref_id, title: 'Дом ' + ref_id }));
  await page.route(url, route => route.request().method() === 'GET' ? route.fulfill({ json: prefs }) : fail(route, 'Ошибка записи'));
  await page.route(url + '?preview=1', route => route.fulfill({ json: { diff: { moved: [], warnings_added: [] } } }));
  await edit(page, 'openGuestCard', guest.id);
  await page.route(url + '?preview=1', route => fail(route, 'Ошибка проверки'), { times: 1 });
  await page.locator('[data-pref-del="0"]').click();
  await toast(page, 'Ошибка проверки');
  await page.route(url + '?preview=1', route => route.fulfill({ json: { diff: { moved: [], warnings_added: [] },
    overbook_refused: 'Нет мест' } }), { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(url + '?preview=1'), page.locator('[data-pref-up="1"]').click()]);
  expect(req.postDataJSON().prefs.map(x => [x.ref_id, x.priority])).toEqual([[2, 2], [1, 1]]);
  await expect(page.locator('[data-pref-apply]')).toBeDisabled();
  await page.locator('[data-pref-cancel]').click();
  await page.locator('[data-pref-del="1"]').click();
  await toast(page, 'Ошибка записи');
  await expect(page.locator('[data-pref-row="0"]')).toContainText('Дом 1');
  await expect(page.locator('[data-pref-row]')).toHaveCount(2);
});

test('флажки брони и гостя независимы, особую дату можно убрать', async ({ page }) => {
  await page.route('**/api/stays/fund', async route => {
    const response = await route.fetch();
    const fields = ['guest', 'reservation'].map(target => ({ target, kind: 'bool', code: target, title: target }));
    await route.fulfill({ json: { ...await response.json(), fields } });
  });
  await edit(page, 'openReservationForm');
  await page.locator('[data-rf-field=reservation]').check();
  await page.locator('#modal [data-close]').click();
  await edit(page, 'openGuestForm');
  await expect(page.locator('[data-gf-field=guest]')).not.toBeChecked();
  await page.locator('#gf-sd-add').click();
  await page.locator('[data-sd-del]').click();
  await expect(page.locator('[data-sd-date]')).toHaveCount(0);
});

test('ошибки поиска, добавления и удаления связи сохраняют карточку гостя', async ({ page }) => {
  const { rows } = await (await page.request.get('/api/stays/guests/list?limit=2')).json();
  const [guest, other] = rows;
  const path = '**/api/stays/guests/' + guest.id;
  const url = path + '/card';
  await page.route(url, async route => {
    const card = await (await route.fetch()).json();
    await route.fulfill({ json: { ...card, links: [{ id: 88, kind: 'assistant', name: 'Помощник', label: 'ассистент' }] } });
  });
  await edit(page, 'openGuestCard', guest.id);
  await page.route(path, route => fail(route, 'Ошибка профиля'));
  await page.locator('#gc-edit').click();
  await toast(page, 'Ошибка профиля');
  await page.route('**/api/stays/guest-links/88', route => fail(route, 'Ошибка удаления'));
  await page.locator('[data-link-del="88"]').click();
  await toast(page, 'Ошибка удаления');
  await expect(page.locator('#gc-links')).toContainText('Помощник');
  const input = page.locator('#gc-link-q');
  const lookup = '**/api/stays/guests?details=1&*';
  await page.route(lookup, route => fail(route, 'Поиск связей недоступен'), { times: 1 });
  await input.fill('Поиск');
  await toast(page, 'Поиск связей недоступен');
  await page.route(lookup, route => route.fulfill({ json: [{ id: other.id, short: 'Связь' }] }));
  await input.fill('Связь');
  await page.locator('[data-link-pick]').click();
  await page.route(path + '/links', route => fail(route, 'Ошибка добавления'));
  await page.locator('#gc-link-add').click();
  await toast(page, 'Ошибка добавления');
  await expect(page.locator('#gc-link-add')).toBeEnabled();
  await page.route('**/api/stays/guest-links/88', route => route.fulfill({ json: {} }));
  await page.route(url, route => fail(route, 'Ошибка обновления'));
  await page.locator('[data-link-del="88"]').click();
  await toast(page, 'Ошибка обновления');
});

test('при неполном ответе семейных связей редакторы показывают ошибку', async ({ page }) => {
  await mockBooking(page);
  await page.route(bookingPath + '/linked-guests', r => r.fulfill({ json: {} }));
  await openMine(page);
  await expect(page.locator('#rf-linked-box')).toContainText('Не удалось прочитать связи гостей');
  await page.locator('#modal [data-close]').click();
  const guest = (await (await page.request.get('/api/stays/guests/list?limit=1')).json()).rows[0];
  await page.route('**/api/stays/guests/' + guest.id + '/family', r => r.fulfill({ json: {} }));
  await page.evaluate(async id => (await import('/static/js/modules/stays_forms.js')).openGuestCard(id, null, { fromFamily: true }), guest.id);
  await page.locator('[data-gc-family-edit]').click();
  await expect(page.locator('[data-family-editor]')).toContainText('Не удалось прочитать семейное дерево');
});

const openMine = page => page.evaluate(async () => {
  const { openReservationForm } = await import('/static/js/modules/stays_forms.js');
  await openReservationForm(874, { mine: true });
});
const linkedPath = bookingPath + '/linked-guests';
const colleague = { guest_id: 910, name: 'Андрей', label: 'коллега' };

for (const count of [1, 5, 10]) {
  test(`связанные гости одним запросом для ${count} проживающих`, async ({ page }) => {
    await mockBooking(page);
    const occupants = Array.from({ length: count }, (_, i) => ({
      ...booking.occupants[0], id: i + 1, guest_id: 500 + i, role: i ? 'guest' : 'main',
    }));
    await page.route(bookingPath, route => route.fulfill({ json: { ...booking, occupants } }));
    const paths = [];
    await page.route(/\/api\/stays\/(guests\/\d+(\/family)?|reservations\/874\/linked-guests)$/, route => {
      const path = new URL(route.request().url()).pathname;
      paths.push(path);
      return route.fulfill({ json: { guests: [colleague], partial: false } });
    });
    await openMine(page);
    await expect(page.locator('#rf-linked option')).toHaveText(['Андрей · коллега']);
    expect(paths).toEqual(['/api/stays/reservations/874/linked-guests']);
  });
}

test('неполные связи и ошибка повтора сохраняют выбор и примечание батлера', async ({ page }) => {
  await mockBooking(page);
  let attempts = 0;
  await page.route(linkedPath, route => {
    attempts++;
    if (attempts === 2) return fail(route, 'Временно недоступно');
    return route.fulfill({ json: { guests: [colleague], partial: attempts === 1 } });
  });
  await openMine(page);
  const box = page.locator('#rf-linked-box');
  await expect(box).toContainText('Список связанных гостей неполный');
  await page.locator('#rf-note').fill('Встреча у входа');
  await page.locator('#rf-linked-add').click();
  await expect(page.locator('#rf-occupants')).toContainText('Андрей');
  const retry = box.getByRole('button', { name: 'Повторить загрузку' });
  await retry.click();
  await expect(box).toContainText('Не удалось прочитать связи гостей');
  await retry.click();
  await expect(box).toContainText('Нет доступных гостей для добавления');
  await expect(page.locator('#rf-note')).toHaveValue('Встреча у входа');
  await expect(page.locator('#rf-linked-add')).toHaveCount(0);
  await page.locator('[data-occ-del="1"]').click();
  await expect(page.locator('#rf-linked option')).toHaveText(['Андрей · коллега']);
  expect(attempts).toBe(3);
});

test('пустой список связей отличается от ошибки', async ({ page }) => {
  await mockBooking(page);
  await page.route(linkedPath, r => r.fulfill({ json: { guests: [], partial: false } }));
  await openMine(page);
  await expect(page.locator('#rf-linked-box')).toHaveText('Нет доступных гостей для добавления');
  await expect(page.locator('#rf-linked-box button')).toHaveCount(0);
});

test('во время повтора связей удаление добавленного гостя не возвращает старый список', async ({ page }) => {
  await mockBooking(page);
  const release = Promise.withResolvers();
  await page.route(linkedPath, async route => {
    await release.promise;
    await route.fulfill({ json: { guests: [], partial: false } });
  });
  await page.route(linkedPath, route => route.fulfill({ json: { guests: [colleague], partial: true } }), { times: 1 });
  await openMine(page);
  await page.locator('#rf-linked-add').click();
  const box = page.locator('#rf-linked-box');
  try {
    await box.getByRole('button', { name: 'Повторить загрузку' }).click();
    await page.locator('[data-occ-del="1"]').click();
    await expect(box).toContainText('Загрузка связей гостей');
    await expect(box.locator('select')).toHaveCount(0);
  } finally {
    release.resolve();
  }
  await expect(box).toHaveText('Нет доступных гостей для добавления');
});
