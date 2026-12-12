import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const click = (page, selector) => page.locator(selector).click();
const dialog = page => page.getByRole('dialog');
const save = page => dialog(page).locator('[data-save]').click();
const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
const open = (page, screen) => page.goto('/#/settings/' + screen);
const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });
const kind = { id: 71, code: 'leave', name: 'Отпуск', text: 'Прошу отпуск', active: true,
  builtin: false, sort_order: 40, template: { uploaded: false } };

test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
});

test('отказ загрузки департаментов не подменяется пустым списком и не скрывает службы', async ({ page }) => {
  await page.route('**/api/subdivisions', route => route.fulfill({ json: [{ id: 8, name: 'Приём' }] }));
  await page.route('**/api/departments', route => route.fulfill({ json: [{ id: 9, name: 'Номерной фонд' }] }));
  await open(page, 'docs');
  const body = page.locator('#dicts-body');
  await expect(body).toContainText('Номерной фонд');
  await page.route('**/api/departments', route => fail(route, 'Связь прервана'), { times: 1 });
  await click(page, '[data-st=shifts]');
  await expect(page.locator('#sh-add')).toBeVisible();
  await click(page, '[data-st=docs]');
  await expect(body.getByRole('alert')).toContainText('Связь прервана');
  await expect(body).toContainText('Приём');
  await expect(page.locator('#dep-add')).toHaveCount(0);
  await body.getByRole('button', { name: 'Повторить' }).click();
  await expect(body).toContainText('Номерной фонд');
});

test('просмотр справочников без settings.edit не предлагает запись', async ({ page }) => {
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    const me = await response.json();
    await route.fulfill({ response, json: { ...me, permissions: me.permissions.filter(p => p !== 'settings.edit') } });
  });
  await page.route('**/api/departments', route => route.fulfill({ json: [{ id: 9, name: 'Номерной фонд' }] }));
  await page.reload();
  await expect(page.locator('#app:not(.hidden)')).toBeVisible();
  await open(page, 'docs');
  await expect(page.locator('#dicts-body')).toContainText('Номерной фонд');
  await expect(page.locator('#d-add-kind')).toHaveCount(0);
  await expect(page.locator('#dicts-body button, #dicts-body input')).toHaveCount(0);
});

test('правка отсутствия сохраняет привязку к скрытому заявлению', async ({ page }) => {
  await page.route('**/api/docs/kinds', route => route.fulfill({ json: { kinds: [{ ...kind, active: false }] } }));
  await open(page, 'docs');
  await expect(page.locator('[data-kind="71"]')).toBeVisible();
  const shift = { id: 42, kind: 'absence', code: 'OFF', doc_type: kind.code, name: 'Отсутствие',
    start_time: '09:00', end_time: '18:00', color: '#223344', punch_in_allowed: false };
  await page.route('**/api/shift-types?include_archived=true', route => route.fulfill({ json: [shift] }));
  await click(page, '[data-st=shifts]');
  await click(page, '[data-stab=absence]');
  await click(page, '[data-shift="42"]');
  await expect(page.locator('#sh-doc')).toHaveValue(kind.code);
  await page.locator('#sh-name').fill('Новое название');
  await page.locator('#sh-eff').fill('2027-01-01');
  await page.route('**/api/shift-types/42', route => route.fulfill({ json: shift }));
  const [request] = await Promise.all([page.waitForRequest('**/api/shift-types/42'), save(page)]);
  expect(request.postDataJSON()).toMatchObject({ name: 'Новое название', doc_type: kind.code,
    effective_from: '2027-01-01', punch_in_allowed: false, is_working: false });
  await toast(page, 'Словарь смен обновлён');
  await click(page, '#sh-add');
  await page.locator('#sh-kind').selectOption('absence');
  await expect(page.locator('#sh-doc option[value=leave]')).toHaveCount(0);
});

test('после смены ночных часов на дневные длительность и признак ночной смены согласованы', async ({ page }) => {
  await open(page, 'shifts');
  await click(page, '#sh-add');
  await page.locator('#sh-start').fill('20:00');
  await page.locator('#sh-end').fill('08:15');
  await expect(page.locator('#sh-hours')).toContainText('12 ч 15 мин');
  await expect(page.locator('#sh-overnight')).toBeChecked();
  await page.locator('#sh-start').fill('07:00');
  await expect(page.locator('#sh-hours')).toContainText('1 ч 15 мин');
  await expect(page.locator('#sh-overnight')).not.toBeChecked();
  await page.locator('#sh-end').clear();
  await expect(page.locator('#sh-hours')).toBeEmpty();
});

for (const [prefix, resource] of [['dep', 'departments'], ['sub', 'subdivisions']]) {
  test(`создание, переименование и удаление с повтором после ошибки — ${resource}`, async ({ page }) => {
    let rows = [];
    const writes = [];
    const rejected = new Set();
    await page.route(new RegExp('/api/' + resource + '(/81)?$'), route => {
      const req = route.request();
      const method = req.method();
      if (method === 'GET') return route.fulfill({ json: rows });
      if (!rejected.has(method)) {
        rejected.add(method);
        return fail(route, 'Отказ ' + method);
      }
      const body = req.postDataJSON();
      writes.push([method, new URL(req.url()).pathname, body?.name]);
      rows = method === 'DELETE' ? [] : [{ id: 81, name: body.name }];
      return route.fulfill({ json: rows[0] || { ok: true } });
    });
    await open(page, 'docs');
    const input = page.locator('#' + prefix + '-new');
    const add = page.locator('#' + prefix + '-add');
    await add.click();
    await toast(page, 'Введите название');
    await input.fill('  Консьерж  ');
    await input.press('End');
    await input.press('Enter');
    await toast(page, 'Отказ POST');
    await add.click();
    const rename = page.locator('[data-' + prefix + '-ren="81"]');
    await rename.click();
    await expect(page.locator('#dict-name')).toHaveValue('Консьерж');
    await page.locator('#dict-name').clear();
    await click(page, '[data-ok]');
    await expect(dialog(page)).toBeVisible();
    await page.locator('#dict-name').fill('  Ресепшен ');
    await click(page, '[data-ok]');
    await toast(page, 'Отказ PUT');
    await click(page, '[data-ok]');
    await expect(page.locator('#dicts-body')).toContainText('Ресепшен');
    const remove = page.locator('[data-' + prefix + '-del="81"]');
    await remove.click();
    await click(page, '[data-no]');
    expect(rejected.has('DELETE')).toBe(false);
    await remove.click();
    await click(page, '[data-yes]');
    await toast(page, 'Отказ DELETE');
    await remove.click();
    await click(page, '[data-yes]');
    await expect(remove).toHaveCount(0);
    expect(writes).toEqual([['POST', '/api/' + resource, 'Консьерж'],
      ['PUT', '/api/' + resource + '/81', 'Ресепшен'], ['DELETE', '/api/' + resource + '/81', undefined]]);
  });
}

test('вид заявления создаётся, скрывается и удаляется с указанием числа отвязанных смен', async ({ page }) => {
  let kinds = [];
  const writes = [];
  await page.route(/\/api\/docs\/kinds(\/71)?$/, route => {
    const req = route.request();
    if (req.method() === 'GET') return route.fulfill({ json: { kinds, placeholders: { today: 'Дата печати' } } });
    writes.push([req.method(), req.postDataJSON()]);
    kinds = req.method() === 'DELETE' ? [] : [{ ...kind, ...req.postDataJSON() }];
    return route.fulfill({ json: kinds[0] || { shifts_cleared: 2 } });
  });
  await open(page, 'docs');
  await click(page, '#d-add-kind');
  await dialog(page).locator('summary').click();
  await expect(dialog(page)).toContainText('{today}');
  await save(page);
  await toast(page, 'Введите название');
  await page.locator('#k-code').fill(' leave ');
  await page.locator('#k-name').fill(' Отпуск ');
  await page.locator('#k-text').fill(kind.text);
  await page.route('**/api/docs/kinds', route => fail(route, 'Код занят'), { times: 1 });
  await save(page);
  await toast(page, 'Код занят');
  await save(page);
  const row = page.locator('[data-kind="71"]');
  await row.click();
  await expect(page.locator('#k-code')).toBeDisabled();
  await page.locator('#k-active').uncheck();
  await save(page);
  await toast(page, 'Вид заявления сохранён');
  await row.click();
  await expect(page.locator('#k-active')).not.toBeChecked();
  await page.route('**/api/docs/kinds/71', route => fail(route, 'Нельзя удалить вид'), { times: 1 });
  await click(page, '[data-del]');
  await click(page, '[data-yes]');
  await toast(page, 'Нельзя удалить вид');
  await row.click();
  await click(page, '[data-del]');
  await click(page, '[data-yes]');
  await toast(page, 'отвязано смен: 2');
  await expect(row).toHaveCount(0);
  const body = { name: kind.name, text: kind.text, sort_order: 100 };
  expect(writes).toEqual([['POST', { ...body, code: kind.code, active: true }],
    ['PUT', { ...body, active: false }], ['DELETE', null]]);
});

test('после ошибки можно повторно выбрать тот же бланк, затем отменить и подтвердить удаление', async ({ page }) => {
  let uploaded = false;
  const file = { name: 'form.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    buffer: Buffer.from('fixture') };
  await page.route('**/api/docs/kinds', route => route.fulfill({ json: { kinds: [{ ...kind,
    template: { uploaded, filename: file.name, placeholders: ['today'] } }] } }));
  await page.route('**/api/docs/sample?type=leave', route => route.fulfill({ body: file.buffer, contentType: file.mimeType }));
  await page.route('**/api/docs/templates?type=leave', route => {
    uploaded = route.request().method() === 'POST';
    return route.fulfill({ json: { placeholders: ['today'] } });
  });
  await open(page, 'docs');
  const row = page.locator('[data-kind="71"]');
  await row.click();
  const [download] = await Promise.all([page.waitForEvent('download'), click(page, '#k-sample')]);
  expect(download.suggestedFilename()).toBe('sample_leave.docx');
  const input = page.locator('#k-file');
  await input.setInputFiles([]);
  await expect(dialog(page)).toBeVisible();
  await page.route('**/api/docs/templates?type=leave', route => route.fulfill({ status: 503, body: 'offline' }), { times: 1 });
  await input.setInputFiles(file);
  await toast(page, 'Ошибка 503');
  await expect(input).toHaveValue('');
  const [req] = await Promise.all([page.waitForRequest('**/api/docs/templates?type=leave'), input.setInputFiles(file)]);
  expect(req.postDataBuffer().toString()).toContain('filename="form.docx"');
  await toast(page, 'найдено плейсхолдеров: 1');
  await row.click();
  await expect(dialog(page)).toContainText(file.name);
  page.once('dialog', d => d.dismiss());
  await click(page, '#k-tpl-del');
  expect(uploaded).toBe(true);
  await page.route('**/api/docs/templates?type=leave', route => fail(route, 'Бланк занят'), { times: 1 });
  page.once('dialog', d => d.accept());
  await click(page, '#k-tpl-del');
  await toast(page, 'Бланк занят');
  page.once('dialog', d => d.accept());
  await click(page, '#k-tpl-del');
  await toast(page, 'Бланк удалён');
  expect(uploaded).toBe(false);
});

const calendar = { days: [], vip: [], scopes: [{ id: 'all', title: 'Все' }, { id: 'shift', title: 'Сменщики' }] };
const calendarUrl = '**/api/doublepay?year=*';

test('ошибка календаря позволяет повторить загрузку выбранного года', async ({ page }) => {
  await page.route(calendarUrl, route => route.fulfill({ json: calendar }));
  await open(page, 'calendar');
  const label = page.locator('#dp-label');
  const year = Number(await label.textContent());
  await page.route(calendarUrl, route => fail(route, 'Календарь недоступен'), { times: 1 });
  await click(page, '#dp-next');
  await expect(page.locator('#dp-body')).toContainText('Календарь недоступен');
  await page.locator('#dp-body').getByRole('button', { name: 'Повторить' }).click();
  await expect(label).toHaveText(String(year + 1));
});

for (const status of [200, 503]) {
  test(`поздний ответ календаря ${status} не заменяет выбранный год`, async ({ page }) => {
    await page.route(calendarUrl, route => route.fulfill({ json: calendar }));
    await open(page, 'calendar');
    const label = page.locator('#dp-label');
    const year = Number(await label.textContent());
    const late = '**/api/doublepay?year=' + (year + 1);
    const gate = Promise.withResolvers();
    await page.route(late, async route => {
      await gate.promise;
      await route.fulfill({ status, json: calendar });
    });
    try {
      await Promise.all([page.waitForRequest(late), click(page, '#dp-next')]);
      await click(page, '#dp-prev');
      await expect(label).toHaveText(String(year - 1));
    } finally {
      const response = page.waitForResponse(late);
      gate.resolve();
      await (await response).finished();
    }
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(label).toHaveText(String(year - 1));
  });
}

test('план и флаги в сравнении версий справочников', async ({ page }) => {
  const formatted = await page.evaluate(async () => {
    const { fmtGdValue } = await import('/static/js/modules/dicts.js');
    return [['yes', 'auto', 'no', 'other'].map(v => fmtGdValue('plan_equals_fact', v)),
      [true, 'true', 1, false, 0].map(v => fmtGdValue('overtime', v))];
  });
  expect(formatted).toEqual([['Да', 'Авто', 'Нет', 'other'], ['Да', 'Да', 'Да', 'Нет', 'Нет']]);
});

test('дни и ВИП-периоды проверяют ввод и сохраняют его после отказа сервера', async ({ page }) => {
  const data = structuredClone(calendar);
  const writes = [];
  await page.route(calendarUrl, route => route.fulfill({ json: data }));
  await page.route('**/api/doublepay/**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const body = req.postDataJSON();
    writes.push([req.method(), path, body]);
    if (req.method() === 'DELETE') {
      if (path.endsWith('/days/51')) data.days = [];
      if (path.endsWith('/vip/52')) data.vip = [];
      return route.fulfill({ json: { ok: true } });
    }
    if (path.endsWith('/days')) {
      data.days = [{ id: 51, day: 1, month: 1, weekday: 'пт', scope: 'shift', scope_title: 'Сменщики', note: body.note }];
      return route.fulfill({ json: { added: 1, updated: 0 } });
    }
    data.vip = [{ ...body, id: 52, employee_full_name: 'Иванов Иван', days: 2, author: 'Кадры' }];
    return route.fulfill({ json: { item: data.vip[0] } });
  });
  await open(page, 'calendar');
  await click(page, '#dp-add');
  await toast(page, 'Введите список дат или период');
  await click(page, '#vip-add');
  await toast(page, 'Выберите сотрудника');
  expect(writes).toEqual([]);
  await page.locator('#dp-scope').selectOption('shift');
  await page.locator('#dp-start').fill('2027-01-01');
  await page.locator('#dp-end').fill('2027-01-03');
  await page.locator('.dp-wd input[value="4"]').check();
  await page.locator('#dp-note').fill('  Праздник ');
  await page.route('**/api/doublepay/days', route => fail(route, 'Отказ календаря'), { times: 1 });
  await click(page, '#dp-add');
  await toast(page, 'Отказ календаря');
  await click(page, '#dp-add');
  await expect(page.locator('.dp-chip')).toContainText('Праздник');
  expect(writes[0]).toEqual(['POST', '/api/doublepay/days', { dates: '', start: '2027-01-01', end: '2027-01-03',
    weekdays: [4], scope: 'shift', note: 'Праздник' }]);
  const employee = Number(await page.locator('#vip-emp').inputValue());
  expect(employee).toBeGreaterThan(0);
  await page.locator('#vip-start').fill('2027-01-02');
  await page.locator('#vip-end').fill('2027-01-03');
  await page.locator('#vip-note').fill('  Вилла ');
  await page.route('**/api/doublepay/vip', route => fail(route, 'Отказ периода'), { times: 1 });
  await click(page, '#vip-add');
  await toast(page, 'Отказ периода');
  await click(page, '#vip-add');
  await expect(page.locator('#dp-body')).toContainText('Вилла');
  expect(writes[1]).toEqual(['POST', '/api/doublepay/vip', { employee_id: employee,
    start_date: '2027-01-02', end_date: '2027-01-03', note: 'Вилла' }]);
  for (const [button, url] of [['[data-day-del="51"]', 'days/51'], ['[data-vip-del="52"]', 'vip/52']]) {
    await page.route('**/api/doublepay/' + url, route => fail(route, 'Ошибка ' + url), { times: 1 });
    await click(page, button);
    await click(page, '[data-yes]');
    await toast(page, 'Ошибка ' + url);
    await click(page, button);
    await click(page, '[data-yes]');
    await expect(page.locator(button)).toHaveCount(0);
    expect(writes.at(-1).slice(0, 2)).toEqual(['DELETE', '/api/doublepay/' + url]);
  }
});

test('новая рабочая смена сохраняет часы и код после ошибки записи', async ({ page }) => {
  await open(page, 'shifts');
  await click(page, '#sh-add');
  await save(page);
  await toast(page, 'Заполните код и название');
  await page.locator('#sh-code').fill(' test_day ');
  await page.locator('#sh-name').fill(' Дневная ');
  await page.locator('#sh-overnight').check();
  await expect(page.locator('#sh-hours')).toContainText('33 ч');
  await page.locator('#sh-overnight').uncheck();
  await expect(page.locator('#sh-hours')).toContainText('9 ч');
  await page.route('**/api/shift-types', route => route.fulfill({ json: { id: 43 } }));
  await page.route('**/api/shift-types', route => fail(route, 'Смена не создана'), { times: 1 });
  await save(page);
  await toast(page, 'Смена не создана');
  const [request] = await Promise.all([page.waitForRequest('**/api/shift-types'), save(page)]);
  expect(request.method()).toBe('POST');
  expect(request.postDataJSON()).toMatchObject({ code: 'TEST_DAY', name: 'Дневная', kind: 'work',
    start_time: '08:00', end_time: '17:00', overnight: false, effective_from: null,
    is_working: true, counts_as_worked: true, punch_in_allowed: true, punch_out_allowed: true, doc_type: '' });
  await toast(page, 'Словарь смен обновлён');
});

test('отказ справочника табельных кодов не блокирует открытие смены и повторную загрузку', async ({ page }) => {
  const codes = '**/api/shift-types/tabel-codes';
  await page.route(codes, route => fail(route, 'Коды недоступны'));
  await Promise.all([page.waitForResponse(codes), page.reload()]);
  await open(page, 'shifts');
  await Promise.all([page.waitForResponse(codes), click(page, '#sh-add')]);
  await expect(page.locator('#sh-code')).toBeVisible();
  await click(page, '[data-cancel]');
  await page.route(codes, route => route.fulfill({ json: { codes: [{ code: 'Я' }] } }));
  await Promise.all([page.waitForResponse(codes), click(page, '#sh-add')]);
  await expect(page.locator('#sh-code')).toBeVisible();
});

test('календарь без права записи показывает дни и периоды без кнопок изменения', async ({ page }) => {
  await page.route('**/api/auth/me', async route => {
    const response = await route.fetch();
    const me = await response.json();
    await route.fulfill({ response, json: { ...me, permissions: me.permissions.filter(p => p !== 'settings.doublepay') } });
  });
  await page.route(calendarUrl, route => route.fulfill({ json: { ...calendar,
    days: [{ id: 10, day: 3, month: 2, weekday: 'сб', is_weekend: true, scope: 'special', scope_title: 'Особые' },
      { id: 11, day: 1, month: 1, weekday: 'пт', scope: 'week5', scope_title: 'Пятидневка' }],
    vip: [{ id: 20, employee_name: 'Иванов', start_date: '2027-01-01', end_date: '2027-01-01', days: 1 }],
  } }));
  await page.reload();
  await expect(page.locator('#app:not(.hidden)')).toBeVisible();
  await open(page, 'calendar');
  await expect(page.locator('.dp-chip').first()).toContainText('01.01');
  await expect(page.locator('.dp-chip.we')).toContainText('03.02');
  await expect(page.locator('.dp-chip.we')).toContainText('special');
  await expect(page.locator('#dp-body')).toContainText('Иванов');
  await expect(page.locator('#dp-add, #vip-add, [data-day-del], [data-vip-del]')).toHaveCount(0);
});

test('при истечении сессии загрузка бланка возвращает к входу', async ({ page }) => {
  await page.route('**/api/docs/kinds', route => route.fulfill({ json: { kinds: [{ ...kind, builtin: true,
    template: { uploaded: true, filename: null, placeholders: [] } }] } }));
  await open(page, 'docs');
  await click(page, '[data-kind="71"]');
  await expect(dialog(page)).toContainText('встроенный вид');
  await expect(dialog(page)).not.toContainText('null');
  await page.route('**/api/auth/context', route => route.fulfill({ status: 401, json: {} }));
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401, json: {} }));
  await page.route('**/api/docs/templates?type=leave', route => route.fulfill({ status: 401, json: {} }));
  await page.locator('#k-file').setInputFiles({ name: 'expired.docx', mimeType: 'application/octet-stream',
    buffer: Buffer.from('fixture') });
  await expect(page.locator('#login-screen')).toBeVisible();
});

test('удаление вида без привязок не сообщает об отвязанных сменах', async ({ page }) => {
  await page.route('**/api/docs/kinds', route => route.fulfill({ json: { kinds: [kind] } }));
  await page.route('**/api/docs/kinds/71', route => route.fulfill({ json: { shifts_cleared: 0 } }));
  await open(page, 'docs');
  await click(page, '[data-kind="71"]');
  await click(page, '[data-del]');
  await click(page, '[data-yes]');
  await toast(page, 'Вид удалён');
  await expect(page.locator('#toast-host')).not.toContainText('отвязано смен');
});

test('редактор сохраняет код недоступного заявления и подставляет дату при пустом поле', async ({ page }) => {
  const shift = { id: 43, kind: 'absence', code: 'OLD', doc_type: 'archive_form', name: 'Архивное отсутствие' };
  await page.route('**/api/shift-types?include_archived=true', route => route.fulfill({ json: [shift] }));
  await page.route('**/api/shift-types/43', route => route.fulfill({ json: shift }));
  await open(page, 'shifts');
  await click(page, '[data-stab=absence]');
  await click(page, '[data-shift="43"]');
  await expect(page.locator('#sh-doc')).toHaveValue('archive_form');
  const date = await page.locator('#sh-eff').inputValue();
  await page.locator('#sh-eff').clear();
  const [req] = await Promise.all([page.waitForRequest('**/api/shift-types/43'), save(page)]);
  expect(req.postDataJSON()).toMatchObject({ doc_type: 'archive_form', effective_from: date });
});

test('поздний ответ справочника не заменяет новые данные, вне экрана запросы не выполняются', async ({ page }) => {
  await page.evaluate(async () => {
    const { renderDicts, refreshDoublePay } = await import('/static/js/modules/dicts.js');
    await Promise.all([renderDicts(), refreshDoublePay()]);
  });
  await page.route('**/api/departments', route => route.fulfill({ json: [{ id: 1, name: 'Новый список' }] }));
  await page.route('**/api/subdivisions', route => fail(route, 'Службы недоступны'));
  await open(page, 'docs');
  const body = page.locator('#dicts-body');
  await expect(body.getByRole('alert')).toContainText('Службы недоступны');
  const gate = Promise.withResolvers();
  await page.route('**/api/departments', async route => {
    await gate.promise;
    await route.fulfill({ json: [{ id: 1, name: 'Старый список' }] });
  }, { times: 1 });
  const refresh = () => page.evaluate(async () => (await import('/static/js/modules/dicts.js')).renderDicts());
  const request = page.waitForRequest('**/api/departments');
  const late = refresh();
  try {
    await request;
    await refresh();
  } finally {
    gate.resolve();
    await late;
  }
  await expect(body).toContainText('Новый список');
  await expect(body).not.toContainText('Старый список');
});
