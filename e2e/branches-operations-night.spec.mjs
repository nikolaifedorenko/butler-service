import { test, expect } from './fixtures.mjs';
import { login } from './helpers.mjs';
import { breakNextResponse } from './branches-operations-stream.mjs';

const today = '**/api/night/today';
const archive = '**/api/night/reports?limit=60';
const base = { id: 52, date: '2026-11-27', status: 'open', readonly: false, shift_label: '', deadline: '2026-11-28T08:00:00+03:00' };
const zone = { zone_id: null, name: 'Без зоны', items_total: 0, items_answered: 0, items_bad: 0, items_unanswered: 0, areas_total: 0 };
const area = { id: 21, zone_id: null, zone_name: '', name: 'Стойка', status: 'taken', taken_by_name: 'Крылова',
  taken_by: 9876, items: [], items_answered: 0, items_total: 0, items_unanswered: 0, items_bad: 0 };
const click = (page, selector) => page.locator(selector).click();
const show = async (page, report) => {
  await page.route(today, r => r.fulfill({ json: { available: true, report } }));
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-body .night-work')).toBeVisible();
};
test.beforeEach(async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/api/night/**', r => r.fulfill({ status: 403, json: { detail: 'Действие не предусмотрено' } }));
});

test('архив без записей и смены без закрытия различают повторное открытие', async ({ page }) => {
  await show(page, { ...base, zones: [zone], areas: [] });
  await expect(page.locator('.night-zone')).toContainText('объектов нет');
  await page.route(archive, r => r.fulfill({ json: { reports: [base, { ...base, id: 51, reopened_at: base.deadline, cars_step_done: true }] } }));
  await page.route(archive, r => r.fulfill({ json: { reports: [] } }), { times: 1 });
  await click(page, '#night-archive');
  await expect(page.locator('#modal')).toContainText('Отчётов пока нет');
  await page.keyboard.press('Escape');
  await click(page, '#night-archive');
  await expect(page.locator('#modal tbody tr').first()).toContainText('открыт');
  await expect(page.locator('#modal tbody tr').last()).toContainText('переоткрыт');
  await expect(page.locator('#modal tbody tr').last()).toContainText('готово');
});

test('у объектов без зоны видны замечания и закрытый объект без пунктов', async ({ page }) => {
  const closed = { ...area, items: undefined, id: 22, status: 'done', closed_at: base.deadline };
  const report = { ...base, reopened_at: base.deadline,
    zones: [{ ...zone, areas_total: 2, done: 1, taken: 1, items_total: 1, items_bad: 1, items_answered: 1 }],
    areas: [{ ...area, items_total: 1, items_bad: 1, items_answered: 1, items: [{ id: 711, answer: 'bad', text: 'Освещение' }] }, closed],
    interceptions: [{ area_name: 'Стойка', from_user_name: '', to_user_name: '', ts: null }] };
  await show(page, report);
  await click(page, '[data-zone-open="0"]');
  await expect(page.locator('[data-sec-open="21"]')).toHaveText('Перехватить');
  await click(page, '[data-ofilter=bad]');
  await expect(page.locator('.night-object')).toHaveCount(1);
  await click(page, '[data-ofilter=all]');
  await click(page, '[data-sec-open="22"]');
  await expect(page.locator('.night-area')).toContainText('закрыта');
  await expect(page.locator('.night-area')).toContainText('Пунктов нет');
  report.areas = [];
  report.zones = [];
  await click(page, '#night-refresh');
  await expect(page.locator('.night-objects')).toContainText('Объектов в зоне нет');
  await click(page, '[data-crumb=zones]');
  await expect(page.locator('.night-zones')).toContainText('Зоны обхода не настроены');
});

test('повтор ответа снимает отметку и очистка выбора фото не загружает файл', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const id = await page.evaluate(() => window.state.user.id);
  const item = { id: 711, answer: 'ok', text: 'Освещение', answered_by_name: 'Ночной батлер', answered_at: null };
  await show(page, { ...base, zones: [{ ...zone, areas_total: 1, taken: 1 }],
    areas: [{ ...area, taken_by: id, items: [item], items_total: 1, items_answered: 1 }] });
  await expect(page.locator('.night-work-resume')).toContainText('Без зоны');
  await click(page, '.night-work-resume button');
  const answer = '**/api/night/items/711/answer';
  const photos = [];
  await page.route('**/api/night/items/711/photo', r => { photos.push(r.request()); return r.abort(); });
  await page.locator('[data-photo="711"]').setInputFiles([]);
  const [req] = await Promise.all([page.waitForRequest(answer), click(page, '[data-ans=ok]')]);
  expect(req.postDataJSON()).toEqual({ answer: '', comment: '' });
  expect(photos).toEqual([]);
});

test('выгрузка из текущей смены без имени файла сохраняет расширение PDF', async ({ page }) => {
  await show(page, { ...base, zones: [], areas: [] });
  await page.route('**/api/night/reports/52/export.pdf', r => r.fulfill({ contentType: 'application/pdf', body: '%PDF-1.7' }));
  const [download] = await Promise.all([page.waitForEvent('download'), click(page, '#night-pdf')]);
  expect(download.suggestedFilename()).toMatch(/\.pdf$/);
});

const inspection = '**/api/night/reports/52/cars';
const car = { id: 82, number: 'Э-82', status: 'busy', status_title: 'Занят', holder_name: 'Крылова', location: '' };
const check = { found: false, taken_after_check: true, location: '', found_location: '', moved: false, charge: '' };
const work = { ...base, cars_step_done: true, areas: [{ ...area, is_cars: true }], zones: [] };

test('в закрытой смене замечания по отсутствующему кару доступны только для чтения', async ({ page }) => {
  await show(page, { ...work, readonly: true, status: 'closed', closed_at: base.deadline });
  await page.route(inspection, r => r.fulfill({ json: { checked: 1, total: 1, problems: 1, cars_step_done: true,
    list: [{ car, check, checked: true }] } }));
  await click(page, '#night-cars-open');
  const modal = page.locator('#modal');
  for (const label of ['замечаний: 1', 'не найден', 'взят после проверки', 'место не указано']) await expect(modal).toContainText(label);
  await expect(modal.locator('[data-car-check], [data-finish]')).toHaveCount(0);
});

test('пропавший из обхода кар и ошибка чтения не заменяют список пустой формой', async ({ page }) => {
  await show(page, work);
  let list = [{ car, check, checked: true }];
  await page.route(inspection, r => r.fulfill({ json: { checked: list.length, total: list.length, cars_step_done: true, list } }));
  await click(page, '#night-cars-open');
  await expect(page.locator('#modal [data-finish]')).toContainText('Шаг завершён');
  list = [];
  await page.route(inspection, r => r.fulfill({ status: 422, json: { detail: 'Сбой чтения отметки' } }), { times: 1 });
  await click(page, '[data-car-check="82"]');
  await expect(page.locator('#toast-host')).toContainText('Сбой чтения отметки');
  await click(page, '[data-car-check="82"]');
  await expect(page.locator('#toast-host')).toContainText('Кар не найден в обходе');
  await page.keyboard.press('Escape');
  await click(page, '#night-cars-open');
  await expect(page.locator('#modal')).toContainText('Активных каров нет');
});

for (const moved of [true, false]) {
  test('повторная отметка учитывает место прежней проверки, перепарковка ' + (moved ? 'была' : 'отсутствовала'), async ({ page }) => {
    await show(page, work);
    const saved = { ...check, found: true, location: 'Вход', moved };
    await page.route(inspection, r => r.fulfill({ json: { checked: 1, total: 1, list: [{ car, check: saved, checked: true }] } }));
    await click(page, '#night-cars-open');
    await expect(page.locator('#modal')).toContainText(moved ? '— → Вход' : 'Вход');
    await click(page, '[data-car-check="82"]');
    await expect(page.locator('#modal')).toContainText('держит Крылова');
    await expect(page.locator('#nc-found-location')).toHaveValue(moved ? '' : 'Вход');
    await expect(page.locator('#nc-moved')).toBeChecked({ checked: moved });
    await page.locator('#nc-ok').uncheck();
    for (const field of ['canopy', 'clean', 'oncharge']) await page.locator('#nc-' + field).check();
    if (moved) {
      const [move] = await Promise.all([page.waitForRequest(inspection + '/82/check'), click(page, '#modal [data-ok]')]);
      const form = await new Response(move.postDataBuffer(), { headers: { 'content-type': move.headers()['content-type'] } }).formData();
      expect(Object.fromEntries(form)).toMatchObject({ found: 'true', moved: 'true', location: 'Вход' });
      await expect(page.locator('#toast-host')).toContainText('Действие не предусмотрено');
    }
    await page.locator('#nc-found').uncheck();
    await expect(page.locator('#nc-moved-row')).toBeHidden();
    const [req] = await Promise.all([page.waitForRequest(inspection + '/82/check'), click(page, '#modal [data-ok]')]);
    const body = await new Response(req.postDataBuffer(), { headers: { 'content-type': req.headers()['content-type'] } }).formData();
    expect(Object.fromEntries(body)).toMatchObject({ found: 'false', moved: 'false', location: '', condition: 'bad',
      canopy: 'true', clean: 'true', on_charge: 'true' });
  });
}

test('архив открывается с компьютера без раскрытия мобильных действий', async ({ page }) => {
  await show(page, { ...base, zones: [], areas: [] });
  const previous = { ...base, id: 51, date: '2026-11-26', readonly: true, status: 'closed', closed_at: base.deadline };
  await page.route(archive, r => r.fulfill({ json: { reports: [previous] } }));
  await page.route('**/api/night/reports/51', r => r.fulfill({ json: { report: previous } }));
  await click(page, '#night-archive');
  await click(page, '[data-open="51"]');
  await expect(page.locator('#night-body')).toContainText('Смена закрыта');
  await expect(page.locator('#night-sub')).toContainText('26.11.2026');
});

test('после перехвата другим сотрудником можно заново взять объект', async ({ page }) => {
  const employee = await page.evaluate(() => window.state.user.id);
  const report = { ...base, areas: [{ ...area, taken_by: employee }], zones: [{ ...zone, areas_total: 1 }] };
  await show(page, report);
  await page.route('**/api/night/sections/21/take', r => r.fulfill({ json: { already: true } }));
  await click(page, '[data-zone-open="0"]');
  await click(page, '[data-sec-open="21"]');
  await expect(page.locator('[data-sec-take="21"]')).toContainText('Продолжить');
  report.areas = [area];
  await click(page, '#night-refresh');
  await expect(page.locator('[data-sec-take="21"]')).toContainText('Перехватить');
});

test('удаление фотографии обновляет карточку отметки без повторного входа', async ({ page }) => {
  const photo = { id: 97, url: '/api/photos/97', filename: 'car.jpg', media_type: 'photo' };
  const saved = { ...check, moved: true, found: true, location: '', photos: [photo] };
  await show(page, work);
  await page.route(inspection, r => r.fulfill({ json: { checked: 1, total: 1, list: [{ car, check: saved, checked: true }] } }));
  await page.route('**/api/photos/97', r => {
    if (r.request().method() === 'DELETE') { saved.photos = []; return r.fulfill({ json: { ok: true } }); }
    return r.fulfill({ contentType: 'image/jpeg', body: Buffer.alloc(0) });
  });
  await click(page, '#night-cars-open');
  await click(page, '[data-car-check="82"]');
  await click(page, '[data-photo-del="97"]');
  await click(page, '#modal [data-yes]');
  await expect(page.locator('#nc-found')).toBeVisible();
  await expect(page.locator('[data-photo-del]')).toHaveCount(0);
  await page.locator('#nc-cam').setInputFiles({ name: '', mimeType: 'image/jpeg', buffer: Buffer.from('test') });
  const [req] = await Promise.all([page.waitForRequest(inspection + '/82/check'), click(page, '#modal [data-ok]')]);
  const data = await new Response(req.postDataBuffer(), { headers: { 'content-type': req.headers()['content-type'] } }).formData();
  expect(data.get('file').name).toBe('photo.jpg');
});

test('просмотр смены без права закрытия не даёт закрыть и переоткрыть отчёт', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'night.close'); });
  await show(page, { ...base, zones: [], areas: [] });
  await expect(page.locator('#night-docx')).toBeVisible();
  await expect(page.locator('#night-close, #night-reopen')).toHaveCount(0);
});

test('неизвестный статус кара сохраняет подпись, обрыв потока проверки оставляет список', async ({ page }) => {
  await show(page, work);
  const next = { ...car, status: 'reserved', status_title: 'Зарезервирован' };
  await page.route(inspection, r => r.fulfill({ json: { checked: 0, total: 1, list: [{ car: next, checked: false }] } }));
  await click(page, '#night-cars-open');
  await expect(page.locator('#modal .badge.muted').filter({ hasText: next.status_title })).toBeVisible();
  await breakNextResponse(page, '/api/night/reports/52/cars');
  await click(page, '[data-car-check="82"]');
  await expect(page.locator('#toast-host')).toContainText('NetworkError');
  await expect(page.locator('[data-car-check="82"]')).toBeEnabled();
});

test('в архивном отчёте свободный объект и пропущенные пункты отмечены нейтрально', async ({ page }) => {
  const pending = { ...area, status: 'free', status_title: 'Свободно', taken_by: null, taken_by_name: '',
    items_total: 1, items_unanswered: 1, items: [{ id: 711, text: 'Освещение', answer: '', answer_title: 'Не проверено' }] };
  await show(page, { ...base, status: 'closed', readonly: true, closed_at: base.deadline,
    zones: [{ ...zone, free: 1, areas_total: 1, items_total: 1, items_unanswered: 1 }], areas: [pending] });
  await click(page, '[data-zone-open="0"]');
  const status = selector => page.locator(selector + ' .badge.muted').filter({ hasText: pending.status_title });
  await expect(status('.night-object')).toBeVisible();
  await click(page, '[data-sec-open="21"]');
  await expect(status('.night-area')).toBeVisible();
  await expect(page.locator('[data-item="711"] .badge.muted')).toHaveText('Не проверено');
  await expect(page.locator('[data-ans]')).toHaveCount(0);
});

test('если в ответе нет данных отчёта, можно открыть архив и повторить загрузку', async ({ page }) => {
  await page.route(today, r => r.fulfill({ json: { available: true, report: { ...base, zones: [], areas: [] } } }));
  await page.route(today, r => r.fulfill({ json: { available: true } }), { times: 1 });
  await page.evaluate(() => window.navigate('night'));
  await expect(page.locator('#night-body')).toContainText('Отчёта пока нет');
  await expect(page.locator('#night-archive')).toBeVisible();
  await expect(page.locator('#night-close')).toHaveCount(0);
  await click(page, '#night-refresh');
  await expect(page.locator('#night-body .night-work')).toBeVisible();
});
