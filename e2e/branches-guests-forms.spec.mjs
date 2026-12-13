import { expect, test } from './fixtures.mjs';
import { click, fail, prepare, toast } from './visits.mjs';

const guest = { id: 729, last_name: 'Леснов', revision: 2, fields: {}, preferences: {}, special_dates: [], vip_code_id: 3 };
const vip = { id: 3, code: '07', archived: true, title: '' };
const guestUrl = '**/api/stays/guests/729';
const card = { id: 804, check_in: '2026-11-08', check_out: '2026-11-10', occupants: [{ guest_id: 729, name: 'Леснов' }] };
const form = (page, name, data, mine = false) => page.evaluate(async ([name, data, mine]) => {
  const mod = await import('/static/js/modules/stays_forms.js');
  await mod[name](data, undefined, { mine });
}, [name, data, mine]);
const fund = async (page, extra = {}) => {
  await page.route('**/api/stays/fund', async r => {
    const response = await r.fetch();
    await r.fulfill({ json: { ...await response.json(), vip_codes: [vip], fields: [], ...extra } });
  });
};
const submit = async (page, url, button = '#rf-preview') => {
  const [req] = await Promise.all([page.waitForRequest(url), click(page, button)]);
  await (await req.response()).finished();
  return req.postDataJSON();
};

test('пара и ручное назначение батлера передают исполнителей, перегрузка выделена в проверке', async ({ page }) => {
  await prepare(page);
  await fund(page, { escorts: [21, 22].map(employee_id => ({ employee_id, active: true, name: 'Батлер ' + employee_id })) });
  const day = card.check_in;
  await form(page, 'openCoverageForm', { ...card, coverage: [{ day, butlers: [] }] });
  const api = '**/api/stays/coverage/';
  await page.route(api + 'candidates?*', r => r.fulfill({ json: [{ name: 'Батлер 21', employee_id: 21, knows_guest: false, load_after: 1 }] }));
  await click(page, '#cf-cand');
  await expect(page.locator('#cf-cand-out button')).toHaveText('Батлер 21 · 1,0');
  await page.locator('#cf-b2').selectOption('22');
  const diff = {
    moved: [{ reservation_id: 15, seg_index: 1, since: day }],
    coverage_changes: [{ day, gained: ['Леснов'] }],
    load_changes: [{ day, before: 1, after: 3, limit: 2 }],
  };
  await page.route(api + 'template?preview=1', r => r.fulfill({ json: { diff } }));
  expect((await submit(page, api + 'template?preview=1')).butlers).toEqual([21, 22]);
  await expect(page.locator('#rf-preview-out')).toContainText('Бронь #15 (сегмент 2) с');
  await expect(page.locator('#rf-preview-out .sp-warn')).toContainText('нагрузка');
  await page.locator('#cf-kind').selectOption('manual');
  await page.locator('[data-cf-day]').selectOption('21');
  await page.route(api + 'days?preview=1', r => r.fulfill({ json: { diff: {} } }));
  expect((await submit(page, api + 'days?preview=1')).days).toEqual([{ day, employee_id: 21 }]);
});

test('выход из группы доступен и без других кандидатов', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/stays/reservations/804/cohabit', r => r.fulfill({ json: [{ ...card, reservation_id: 805, group_id: 7 }] }));
  await form(page, 'openGroupForm', { ...card, group_id: 7 });
  await expect(page.locator('#modal')).toContainText('Подходящих броней нет');
  await page.locator('#gr-leave').check();
  const url = '**/api/stays/groups/leave?preview=1';
  await page.route(url, r => r.fulfill({ json: { diff: {} } }));
  expect(await submit(page, url)).toEqual({ reservation_id: 804 });
  const save = '**/api/stays/groups/leave';
  await page.route(save, r => r.fulfill({ json: { result: {} } }));
  expect(await submit(page, save, '#modal [data-save]')).toEqual({ reservation_id: 804 });
  await toast(page, 'Готово');
});

test('при создании батлером поля VIP скрыты, ошибка ввода допускает повтор', async ({ page }) => {
  await prepare(page, 'ivanov');
  await form(page, 'openGuestForm', null, true);
  await expect(page.locator('#gf-special, #gf-code')).toHaveCount(0);
  const url = '**/api/stays/guests';
  await page.route(url, r => r.fulfill({ json: guest }));
  await page.route(url, r => fail(r, 'Нужна фамилия'), { times: 1 });
  await click(page, '#modal [data-save]');
  await toast(page, 'Нужна фамилия');
  await page.locator('#gf-last').fill(guest.last_name);
  expect(await submit(page, url, '#modal [data-save]')).toMatchObject({ vip_code_id: null, special: false, last_name: guest.last_name });
  await toast(page, 'Гость сохранён');
});

test('архивный код виден в профиле, проверка без изменения броней и конфликт у батлера', async ({ page }) => {
  await prepare(page);
  await fund(page, { fields: [{ code: 'member', target: 'guest', title: 'Участник', kind: 'bool' }] });
  await page.route(guestUrl, r => r.request().method() === 'GET' ? r.fulfill({ json: guest })
    : fail(r, { message: 'Версия устарела', guest_revision: true }, 409));
  await page.route(guestUrl + '?preview=1', r => r.fulfill({ json: { diff: {}, updated_reservations: 0 } }));
  await form(page, 'openGuestForm', guest.id);
  await expect(page.locator('#gf-code option:checked')).toHaveText('07 (в архиве)');
  await page.locator('[data-gf-field=member]').check();
  expect((await submit(page, guestUrl + '?preview=1')).fields).toEqual({ member: true });
  await expect(page.locator('#rf-preview-out')).toContainText('не меняются');
  await expect(page.locator('[data-code-update]')).toHaveCount(0);
  await click(page, '#modal [data-close]');
  await form(page, 'openGuestForm', guest.id, true);
  await expect(page.locator('#gf-code')).toBeDisabled();
  await click(page, '#modal [data-save]');
  await expect(page.locator('#gf-conflict')).toContainText('Версия устарела');
  await expect(page.locator('#modal [data-save]')).toBeDisabled();
});

async function profile(page, editable = true) {
  await fund(page);
  await page.route('**/api/stays/fund/snapshot?*', r => r.fulfill({ json: {
    groups: [{ id: 42, title: 'Юг', path: [45, 42] }, { id: 0, title: 'Без узла', path: [0] }], flags: [], units: [], categories: [], kinds: [],
  } }));
  await page.route(guestUrl + '/card', r => r.fulfill({ json: {
    ...guest, editable, vip_code: vip, note: 'Для встречи', links: [{ kind: 'driver', name: 'Зимов', label: 'водитель', id: 91 }],
    stays: [{ reservation_id: 7, units: [], date_from: card.check_in, date_to: card.check_out, butlers: [] }],
  } }));
  await page.route(guestUrl + '/prefs', r => r.fulfill({ json: [{ kind: 'group', ref_id: 42, title: 'Юг' }] }));
  await page.evaluate(async () => {
    const mod = await import('/static/js/modules/stays_forms.js');
    await mod.openGuestCard(729, () => { window.profileChanged = true; }, { fromFamily: true });
  });
}

test('чужой профиль доступен только для просмотра, видны примечание и бронь без объекта', async ({ page }) => {
  await prepare(page, 'ivanov');
  await profile(page, false);
  await expect(page.locator('#drawer')).toContainText('Для встречи');
  await expect(page.locator('#drawer')).toContainText('07 (в архиве)');
  await expect(page.locator('#gc-history')).toContainText('#7 · без объекта');
  await expect(page.locator('#gc-links')).toContainText('Зимов');
  await expect(page.locator('#gc-prefs')).toContainText('Юг');
  await expect(page.locator('#gc-edit,#gc-link-q,[data-pref-add],[data-pref-del],[data-link-del]')).toHaveCount(0);
});

test('повтор пожелания не сохраняется, пустой справочник блокирует добавление', async ({ page }) => {
  await prepare(page);
  await profile(page);
  await expect(page.locator('[data-pref-ref] option[value="42"]')).toHaveText('/ Юг');
  await page.locator('[data-pref-ref]').selectOption('0');
  await click(page, '[data-pref-add]');
  await expect(page.locator('[data-pref-row]')).toHaveCount(1);
  await page.locator('[data-pref-ref]').selectOption('42');
  await click(page, '[data-pref-add]');
  await toast(page, 'Такое пожелание уже есть');
  await page.locator('[data-pref-kind]').selectOption('flag');
  await expect(page.locator('#gc-prefs')).toContainText('в справочнике пока нет вариантов');
  await expect(page.locator('[data-pref-add]')).toBeDisabled();
  await page.route(guestUrl + '/prefs?preview=1', r => r.fulfill({ json: { diff: { moved: [], warnings_added: [] } } }));
  await page.route(guestUrl + '/prefs', r => r.fulfill({ json: { result: [] } }));
  await click(page, '[data-pref-del]');
  await expect(page.locator('[data-pref-row]')).toHaveCount(0);
  expect(await page.evaluate(() => window.profileChanged)).toBe(true);
});

const idle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
async function delayed(page, url, trigger, meanwhile, reply) {
  const gate = Promise.withResolvers();
  await page.route(url, async r => { await gate.promise; await reply(r); }, { times: 1 });
  const [req] = await Promise.all([page.waitForRequest(url), trigger()]);
  try { await meanwhile(); }
  finally { gate.resolve(); }
  await (await req.response()).finished();
  await idle(page);
}

test('батлер ищет связь только среди своих гостей, закрытие до ответа не возвращает карточку', async ({ page }) => {
  await prepare(page, 'ivanov');
  await profile(page);
  const q = page.locator('#gc-link-q');
  const search = '**/api/stays/guests?details=1&q=*&mine=1';
  await page.route(search, r => r.fulfill({ json: [{ id: 889, short: 'Яров' }] }));
  await delayed(page, search, () => q.fill('Другой'), () => q.fill('Я'), r => fail(r, 'Устаревший поиск'));
  await expect(page.locator('#toast-host')).not.toContainText('Устаревший поиск');
  await expect(page.locator('#gc-link-add')).toBeDisabled();
  await q.fill('Яров');
  await click(page, '[data-link-pick="889"]');
  await delayed(page, guestUrl + '/links', () => click(page, '#gc-link-add'), () => page.keyboard.press('Escape'),
    r => r.fulfill({ json: { ok: true } }));
  await expect(q).toHaveCount(0);
  await expect(page.locator('#toast-host')).not.toContainText('Связь добавлена');
});

test('после ухода с карточки ошибка связи или чтения профиля не беспокоит пользователя', async ({ page }) => {
  await prepare(page);
  await profile(page);
  const close = () => page.keyboard.press('Escape');
  await delayed(page, guestUrl, () => click(page, '#gc-edit'), close, r => fail(r, 'Ошибка профиля'));
  await expect(page.locator('#toast-host')).not.toContainText('Ошибка профиля');
  await profile(page);
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 888, short: 'Яров' }] }));
  await page.locator('#gc-link-q').fill('Яров');
  await click(page, '[data-link-pick="888"]');
  await delayed(page, guestUrl + '/links', () => click(page, '#gc-link-add'), close, r => fail(r, 'Ошибка связи'));
  await expect(page.locator('#toast-host')).not.toContainText('Ошибка связи');
});

test('пока сохраняется профиль, повторный щелчок и закрытие не меняют следующую форму', async ({ page }) => {
  await prepare(page);
  for (const error of [true, false]) {
    await form(page, 'openGuestForm', null);
    await page.locator('#gf-last').fill('Первый');
    const submit = () => click(page, '#modal [data-save]');
    let writes = 0;
    const url = '**/api/stays/guests';
    await page.route(url, r => { writes++; return fail(r, 'Лишняя запись'); });
    await delayed(page, url, submit, async () => {
      await page.keyboard.press('Enter');
      await page.keyboard.press('Escape');
      await form(page, 'openGuestForm', null);
      await page.locator('#gf-last').fill('Следующий');
    }, r => error ? fail(r, 'Отказ сервера') : r.fulfill({ json: guest }));
    expect(writes).toBe(0);
    await expect(page.locator('#gf-last')).toHaveValue('Следующий');
    await expect(page.locator('#toast-host')).not.toContainText(error ? 'Отказ сервера' : 'Гость сохранён');
    await click(page, '#modal [data-close]');
  }
});

const categories = [1, 2, 3].map(id => ({ id, title: 'Категория ' + id, code: 'К' + id }));
const snapshot = { groups: [], flags: [], kinds: [], categories, units: [{ id: 90, category_id: 1, label: 'Озеро', path: [] }] };
const snapshotUrl = '**/api/stays/fund/snapshot?date=';
const reserve = '**/api/stays/reservations';
const url = reserve + '/804';
async function booking(page) {
  await prepare(page);
  await fund(page, {
    labels: [{ id: 8, title: 'Партнёры' }],
    fields: [{ code: 'plan', kind: 'choice', title: 'План', choices: ['День', 'Ночь'] },
      { code: 'event', kind: 'date', title: 'Событие' }].map(x => ({ ...x, target: 'reservation' })),
  });
  await page.route(snapshotUrl + '*', r => r.fulfill({ json: snapshot }));
}

test('метка, тип и дата события попадают в проверку, оплаченная категория остаётся отдельной', async ({ page }) => {
  await booking(page);
  await form(page, 'openReservationForm', null);
  await page.locator('#rf-paid').selectOption('2');
  await page.locator('#rf-category').selectOption('3');
  await page.locator('#rf-label').selectOption('8');
  await page.locator('[data-rf-field=plan]').selectOption('Ночь');
  await page.locator('[data-rf-field=event]').fill(card.check_in);
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 729, short: 'Леснов', vip_code_id: vip.id }] }));
  await page.locator('#rf-guest-q').fill('Леснов');
  await click(page, '[data-pick-guest]');
  await expect(page.locator('#rf-vip-code')).toHaveValue('3');
  const preview = reserve + '?preview=1';
  await page.route(preview, r => r.fulfill({ json: { result: { vip_code: vip, escort: { rule_reasons: [] } }, diff: {} } }));
  expect(await submit(page, preview)).toMatchObject({ label_id: 8, category_id: 3, paid_category_id: 2,
    fields: { plan: 'Ночь', event: card.check_in }, vip_code_id: 3 });
  await expect(page.locator('[data-code-change]')).toContainText('VIP-код: — → 07');
  await expect(page.locator('#rf-escort-hint')).toContainText('не нужен');
});

test('ответ фонда на старую дату не перезаписывает категории, повторная дата берётся из кеша', async ({ page }) => {
  await booking(page);
  await form(page, 'openReservationForm', null);
  const date = page.locator('#rf-check-in');
  const select = page.locator('#rf-category');
  await delayed(page, snapshotUrl + card.check_in, () => date.fill(card.check_in), async () => {
    const fresh = { ...snapshot, categories: [{ ...categories[0], title: 'Свежая' }] };
    await page.route(snapshotUrl + card.check_out, r => r.fulfill({ json: fresh }));
    await date.fill(card.check_out);
    await expect(select).toContainText('Свежая');
  }, r => r.fulfill({ json: { ...snapshot, categories: [{ ...categories[0], title: 'Прежняя' }] } }));
  await expect(select).toContainText('Свежая');
  await date.clear();
  await date.fill(card.check_in);
  await expect(select).toContainText('Прежняя');
});

test('новый поиск без результата отменяет старую ошибку, закрытая бронь не получает проверку', async ({ page }) => {
  await booking(page);
  await form(page, 'openReservationForm', null);
  const q = page.locator('#rf-guest-q');
  const find = '**/api/stays/guests?details=1*';
  await page.route(find, r => r.fulfill({ json: [] }));
  await delayed(page, find, () => q.fill('Первый'), async () => {
    await q.fill('Второй');
    await expect(page.locator('#rf-guest-res')).toContainText('не найдено');
  }, r => fail(r, 'Прежняя ошибка'));
  await expect(page.locator('#rf-guest-res')).toHaveText('не найдено');
  await delayed(page, reserve + '?preview=1', () => click(page, '#rf-preview'), () => page.keyboard.press('Escape'),
    r => r.fulfill({ json: { diff: {}, result: { vip_code: vip } } }));
  await expect(page.locator('#rf-preview-out')).toHaveCount(0);
});

async function existingBooking(page) {
  await booking(page);
  const moves = [{ move_date: '2026-11-10', category_id: 2 }, { move_date: '2026-11-12', category_id: 1 }];
  const dates = [card.check_in, ...moves.map(m => m.move_date), '2026-11-13'];
  const segments = [1, 2, 1].map((category_id, index) => ({
    index, start: dates[index], end: dates[index + 1], category_id, unit_id: index === 0 ? 91 : null, pinned: index === 0,
  }));
  const occupants = [
    { guest_id: 729, name: 'Леснов', role: 'main', date_from: dates[0], date_to: dates[3] },
    { guest_id: 730, name: 'Яров', role: 'guest', date_from: dates[1], date_to: dates[2] },
  ];
  const data = { ...card, check_out: dates.at(-1), category_id: 1, moves, segments, occupants };
  await page.route(url + '/edit-lease', r => r.fulfill({ json: { token: 'test-lease' } }));
  await page.route(url, r => r.fulfill({ json: data }));
  await page.route(url + '?preview=1', r => r.fulfill({ json: { diff: {} } }));
  return data;
}

test('перенос второго сегмента меняет только его переезд', async ({ page }) => {
  const data = await existingBooking(page);
  await page.evaluate(async () => { await (await import('/static/js/modules/stays_forms.js')).openTransferForm(804, 1); });
  await page.locator('#tf-cat').selectOption('3');
  expect(await submit(page, url + '?preview=1')).toMatchObject({
    moves: [{ ...data.moves[0], category_id: 3 }, data.moves[1]], category_id: 1, pins: { 1: null },
  });
});

test('смена дат сдвигает только полное проживание, ручное закрепление можно снять', async ({ page }) => {
  const data = await existingBooking(page);
  await form(page, 'openReservationForm', 804);
  await expect(page.locator('#rf-unit-0')).toHaveValue('');
  await page.locator('#rf-unit-0').selectOption('90');
  await page.locator('#rf-unit-0').selectOption('');
  await page.locator('#rf-check-in').fill('2026-11-07');
  await page.locator('#rf-check-out').fill('2026-11-16');
  const preview = await submit(page, url + '?preview=1');
  expect(preview.pins).toEqual({ 0: null, 1: null, 2: null });
  expect(preview.occupants[0]).toMatchObject({ date_from: '2026-11-07', date_to: '2026-11-16' });
  expect(preview.occupants[1]).toMatchObject({ date_from: data.occupants[1].date_from, date_to: data.occupants[1].date_to });
});

test('среди связанных гостей нет уже проживающего, объект прежней версии показан по номеру', async ({ page }) => {
  await existingBooking(page);
  await page.route(guestUrl, r => r.fulfill({ json: { links: [{ guest_id: 730, name: 'Яров' }, { guest_id: 731, name: 'Громов' }] } }));
  await page.route('**/api/stays/guests/730', r => r.fulfill({ json: { links: [] } }));
  await page.route('**/api/stays/guests/*/family', r => r.fulfill({ json: { people: [], kin: [{ person_id: 733, title: 'Внук' }] } }));
  await page.evaluate(async () => { await (await import('/static/js/modules/stays_forms.js')).openReservationForm(804, { mine: true }); });
  await expect(page.locator('#rf-pins')).toContainText('Объект #91');
  await expect(page.locator('#rf-linked option')).toHaveCount(2);
  await expect(page.locator('#rf-linked option[value="733"]')).toContainText('#733');
  await expect(page.locator('#rf-linked')).toHaveValue('731');
});

test('при уходе до открытия переноса устаревшая аренда освобождается, бронь не загружается', async ({ page }) => {
  await booking(page);
  const lease = url + '/edit-lease';
  const requests = [];
  await page.route(url, r => { requests.push('card'); return fail(r, 'Лишнее чтение'); });
  await page.route(lease, async r => {
    requests.push(r.request().method());
    await page.evaluate(() => { window.inView = false; });
    return r.fulfill({ json: { token: 'test-lease' } });
  });
  await page.evaluate(async () => {
    const { openTransferForm } = await import('/static/js/modules/stays_forms.js');
    await openTransferForm(804, 0, undefined, () => false);
    window.inView = true;
    await openTransferForm(804, 0, undefined, () => window.inView);
  });
  await expect.poll(() => requests).toEqual(['POST', 'DELETE']);
  await expect(page.locator('#tf-cat')).toHaveCount(0);
});

test('номер записи заменяет пустой номер брони при изменении статуса', async ({ page }) => {
  await prepare(page);
  await form(page, 'openStatusForm', { ...card, version: 4, status: 'tentative', status_title: 'предварительная' });
  await expect(page.locator('#modal')).toContainText('Статус брони #804');
  await page.locator('#rs-status').selectOption('confirmed');
  await page.route(url + '/status?preview=1', r => r.fulfill({ json: { diff: {} } }));
  expect(await submit(page, url + '/status?preview=1')).toEqual({ status: 'confirmed', version: 4, new_check_in: null });
});

test('общий подвал проверки передаёт параметры команды и различает ошибки записи и овербукинга', async ({ page }) => {
  await prepare(page);
  const endpoint = '**/api/stays/fund/versions/22?published=1';
  await page.route(endpoint + '&preview=1', r => r.fulfill({ json: {} }));
  await page.route(endpoint, r => r.fulfill({ json: { result: {} } }));
  await page.route(endpoint, r => fail(r, { message: 'Нет мест', overbook: true }, 409), { times: 1 });
  await page.route(endpoint, r => fail(r, 'Не удалось записать'), { times: 1 });
  await page.evaluate(async () => {
    const { previewThenSave, staysBindGatedFoot, formFootView } = await import('/static/js/modules/stays_forms.js');
    const { openModal } = await import('/static/js/core.js');
    const { html } = await import('/static/js/ui/html.js');
    openModal({ title: 'Проверка версии', body: html`<div id="preview-result"></div>`, footer: formFootView(),
      onMount(m) {
        const out = () => m.querySelector('#preview-result');
        const flow = previewThenSave({ url: '/api/stays/fund/versions/22?published=1', method: 'DELETE', body: () => undefined, out });
        staysBindGatedFoot(m, flow, { out });
      },
    });
  });
  const save = page.locator('#modal [data-save]');
  await click(page, '#rf-preview');
  await expect(page.locator('#preview-result')).toContainText('не меняются');
  await save.click();
  await toast(page, 'Не удалось записать');
  await expect(save).toBeEnabled();
  await save.click();
  await expect(save).toBeDisabled();
  await expect(page.locator('#preview-result')).toContainText('Нет мест');
  await click(page, '#rf-preview');
  await save.click();
  await toast(page, 'Готово');
  await expect(save).toHaveCount(0);
});

test('из карточки в дереве можно изменить профиль без обработчика обновления списка', async ({ page }) => {
  await prepare(page);
  await profile(page);
  await page.keyboard.press('Escape');
  await page.evaluate(async () => {
    const { openGuestCard } = await import('/static/js/modules/stays_forms.js');
    await openGuestCard(729, undefined, { fromFamily: true });
  });
  await expect(page.locator('[data-gc-family-open]')).toHaveCount(0);
  await page.route(guestUrl, r => r.fulfill({ json: guest }));
  await click(page, '#gc-edit');
  await page.locator('#gf-note').fill('Изменено');
  await delayed(page, guestUrl + '/card', () => click(page, '#modal [data-save]'), () => page.keyboard.press('Escape'),
    r => fail(r, 'Поздняя ошибка чтения'));
  await expect(page.locator('#toast-host')).not.toContainText('Поздняя ошибка чтения');
  await expect(page.locator('#gc-edit')).toHaveCount(0);
});

test('загрузка категорий после закрытия брони не меняет другую форму', async ({ page }) => {
  await booking(page);
  await form(page, 'openReservationForm', null);
  await delayed(page, snapshotUrl + card.check_in, () => page.locator('#rf-check-in').fill(card.check_in), async () => {
    await page.keyboard.press('Escape');
    await form(page, 'openStatusForm', { ...card, status: 'confirmed', status_title: 'подтверждена' });
    await expect(page.locator('#rf-check-in')).toHaveCount(0);
  }, r => r.fulfill({ json: snapshot }));
  await expect(page.locator('#rs-status')).toBeVisible();
  await expect(page.locator('#toast-host')).not.toContainText('Не удалось завершить действие');
});

test('код нового гостя из более свежего справочника не сбрасывает ручной выбор в брони', async ({ page }) => {
  await booking(page);
  await fund(page, { vip_codes: [{ ...vip, archived: false }] });
  await form(page, 'openReservationForm', null);
  await page.locator('#rf-vip-code').selectOption('3');
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 729, short: 'Леснов', vip_code_id: 7 }] }));
  await page.locator('#rf-guest-q').fill('Леснов');
  await click(page, '[data-pick-guest]');
  await expect(page.locator('[data-occ-role="0"]')).toHaveValue('main');
  await expect(page.locator('#rf-vip-code')).toHaveValue('3');
});

test('смена главного гостя без кода в ответе оставляет вручную заданный VIP-код', async ({ page }) => {
  const data = await existingBooking(page);
  await fund(page, { vip_codes: [{ ...vip, archived: false }] });
  data.occupants[1].name = '';
  await page.route(url, r => r.fulfill({ json: data }));
  await form(page, 'openReservationForm', 804);
  await page.locator('#rf-vip-code').selectOption('3');
  await page.locator('[data-occ-role="0"]').selectOption('guest');
  await page.locator('[data-occ-role="1"]').selectOption('main');
  await expect(page.locator('#rf-vip-code')).toHaveValue('3');
  const result = await submit(page, url + '?preview=1');
  expect(result.occupants[1]).toMatchObject({ role: 'main', guest_id: 730 });
  expect(result.vip_code_id).toBe(3);
});

test('результат без идентификатора не отправляет связь, повторный поиск доступен', async ({ page }) => {
  await prepare(page);
  await profile(page);
  const q = page.locator('#gc-link-q');
  const search = '**/api/stays/guests?details=1*';
  await page.route(search, r => r.fulfill({ json: [{ id: 890, short: 'Яров' }] }));
  await page.route(search, r => r.fulfill({ json: [{ id: null, short: 'Иванов' }] }), { times: 1 });
  let writes = 0;
  await page.route(guestUrl + '/links', r => { writes++; return fail(r, 'Лишняя запись'); });
  await q.fill('Иванов');
  await page.locator('#gc-link-res button').click();
  await click(page, '#gc-link-add');
  await q.fill('Яров');
  await expect(page.locator('[data-link-pick="890"]')).toBeVisible();
  expect(writes).toBe(0);
});
