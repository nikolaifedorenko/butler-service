import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ viewport: { width: 390, height: 844 } });

async function nightFixture(page) {
  await login(page, 'admin');
  const { reports } = await (await page.request.get('/api/night/reports')).json();
  const { id } = reports.find(report => report.status === 'closed');
  const { report } = await (await page.request.get(`/api/night/reports/${id}`)).json();
  return report;
}

function markShiftOpen(report, reopenedAt = null) {
  Object.assign(report, { status: 'open', readonly: false, closed_at: null, close_reason: '',
    result: '', result_title: '—', reopened_at: reopenedAt });
}

/* Seed an open shift from the real report schema so these browser tests can run by day or night. */
async function openShift(page, report, area, owner) {
  const zone = report.zones.find(z => z.zone_id === area.zone_id);
  markShiftOpen(report);
  Object.assign(area, { status: 'taken', status_title: 'в работе', taken_by: owner,
    taken_by_name: 'Дежурный', taken_at: report.deadline });
  report.progress.free -= 1;
  report.progress.taken += 1;
  zone.free -= 1;
  zone.taken += 1;
  await page.route('**/api/night/today', route => route.fulfill({ json: { available: true, report } }));
}

async function openNight(page) {
  await page.evaluate(() => window.navigate('night'));
  const view = page.locator('#view-night');
  await expect(view.locator('[data-zone-open]').first()).toBeVisible();
  return view;
}

async function resumeFixture(page) {
  const report = await nightFixture(page);
  const { user } = await (await page.request.get('/api/auth/me')).json();
  const area = report.areas.find(a => a.zone_id && a.status === 'free' && a.items.length);
  await openShift(page, report, area, user.id);
  const takeRequests = [];
  await page.route(`**/api/night/sections/${area.id}/take`, route => {
    takeRequests.push(route.request().method());
    return route.fulfill({ json: { ok: true, section: area, already: true, warning: null } });
  });
  const view = await openNight(page);
  const resume = view.getByRole('button', { name: 'Продолжить обход' });
  await expect(resume).toBeInViewport();
  return { report, area, view, resume, takeRequests };
}

test('телефон открывает свой чек-лист в его зоне без повторного взятия в работу', async ({ page }) => {
  const { area, view, resume, takeRequests } = await resumeFixture(page);
  expect((await resume.boundingBox()).y).toBeLessThan((await view.locator('[data-zone-open]').first().boundingBox()).y);
  await resume.click();
  await expect(view.locator('.night-area')).toContainText(area.items[0].text);
  expect(takeRequests).toEqual([]);
  await expect(view.locator('[data-crumb=zone]')).toHaveText(area.zone_name);
  await view.locator('[data-crumb=zone]').click();
  await expect(view.locator('.night-object').filter({ hasText: area.name }).first()).toBeVisible();
});

test('в чек-листе комментарий и вложения подписаны, выбранный ответ объявляется', async ({ page }) => {
  const { area, view, resume } = await resumeFixture(page);
  area.items[0].answer = 'bad';
  await resume.click();
  const item = view.locator('.night-item').first();
  await expect(item.getByRole('button', { name: 'Не ОК', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(item.getByRole('button', { name: 'Комментарий' }).locator('svg[aria-hidden="true"]')).toBeVisible();
  for (const name of ['Добавить фото', 'Снять видео']) {
    const input = item.getByLabel(name);
    await expect(input).toHaveAttribute('type', 'file');
    await input.focus();
    await expect(input).toBeFocused();
    await expect(item.locator('label:focus-within')).toBeVisible();
  }
});

for (const staleState of ['object-completed', 'other-owner', 'shift-closed']) {
  test(`продолжение обхода сверяет последнее состояние смены (${staleState})`, async ({ page }) => {
    const { report, area, view, resume, takeRequests } = await resumeFixture(page);
    if (staleState === 'object-completed') Object.assign(area, { status: 'done', status_title: 'закрыта' });
    if (staleState === 'other-owner') area.taken_by += 1;
    if (staleState === 'shift-closed') Object.assign(report, { status: 'closed', readonly: true, result_title: 'неполный' });
    const refreshed = page.waitForResponse('**/api/night/today', { timeout: 8000 });
    await resume.click();
    await refreshed;
    await expect(resume).toBeHidden();
    await expect(view.locator('[data-zone-open]').first()).toBeVisible();
    await expect(view.locator('.night-area')).toHaveCount(0);
    expect(takeRequests).toEqual([]);
    if (staleState === 'shift-closed') await expect(view.locator('.ro-banner')).toContainText('итог: неполный');
  });
}

test('на телефоне чужой обход не предлагается, первая зона предшествует сводке и электрокарам', async ({ page }) => {
  const report = await nightFixture(page);
  const { user } = await (await page.request.get('/api/auth/me')).json();
  const area = report.areas.find(a => a.zone_id && a.status === 'free');
  await openShift(page, report, area, user.id + 1);

  const view = await openNight(page);
  await expect(view.getByRole('button', { name: 'Продолжить обход' })).toHaveCount(0);
  const zone = view.locator('[data-zone-open]').first();
  await expect(zone).toBeInViewport();
  const summary = view.locator('.stat-grid');
  expect((await zone.boundingBox()).y).toBeLessThan((await summary.boundingBox()).y);
  expect((await summary.boundingBox()).height).toBeLessThan(200);
  expect((await summary.boundingBox()).y).toBeLessThan((await view.locator('#night-cars-open').boundingBox()).y);
});

test('проверка электрокаров доступна с телефона в «Действиях»', async ({ page }) => {
  const report = await nightFixture(page);
  const area = report.areas.find(a => a.zone_id && a.status === 'free');
  await openShift(page, report, area, null);
  const view = await openNight(page);
  await view.getByRole('button', { name: 'Действия', exact: true }).click();
  const checkCars = view.locator('#night-head-actions').getByRole('button', { name: 'Проверить электрокары' });
  await expect(checkCars).toBeInViewport();
  await checkCars.click();
  await expect(page.getByRole('heading', { name: 'Проверка электрокаров' })).toBeVisible();
});

test('закрытая смена показывает итог первой, архив и выгрузки доступны по кнопке «Действия»', async ({ page }) => {
  const report = await nightFixture(page);
  await page.route('**/api/night/today', route => route.fulfill({ json: { available: true, report } }));
  const view = await openNight(page);
  const result = view.locator('.ro-banner');
  await expect(result).toContainText(`итог: ${report.result_title}`);
  await expect(result).toBeInViewport();
  expect((await result.boundingBox()).y).toBeLessThan((await view.locator('[data-zone-open]').first().boundingBox()).y);
  await expect(view.getByRole('button', { name: 'Продолжить обход' })).toHaveCount(0);

  await view.locator('[data-zone-open]').first().click();
  await expect(view.locator('#night-obj-q')).toBeVisible();
  const actions = view.getByRole('button', { name: 'Действия', exact: true });
  await expect(actions).toHaveAttribute('aria-expanded', 'false');
  await expect(view.getByRole('button', { name: 'Архив' })).toBeHidden();
  await actions.press('Enter');
  await expect(actions).toHaveAttribute('aria-expanded', 'true');
  await expect(view.getByRole('button', { name: 'DOCX' })).toBeVisible();
  await expect(view.getByRole('button', { name: 'PDF' })).toBeVisible();
  await view.getByRole('button', { name: 'Архив' }).click();
  await expect(page.getByRole('heading', { name: 'Архив ночных отчётов' })).toBeVisible();
  await page.locator(`#modal [data-open="${report.id}"]`).click();
  await expect(result).toContainText(`итог: ${report.result_title}`);
  await expect(view.getByRole('button', { name: 'Архив' })).toBeHidden();
  await actions.click();
  const toToday = view.getByRole('button', { name: 'К текущей смене' });
  await expect(toToday).toBeVisible();
  const docx = page.waitForEvent('download', { timeout: 8000 });
  await view.getByRole('button', { name: 'DOCX' }).click();
  expect((await docx).suggestedFilename()).toMatch(/\.docx$/);

  const pdfPath = `**/api/night/reports/${report.id}/export.pdf`;
  await page.route(pdfPath, route => route.fulfill({
    body: '%PDF-1.4',
    headers: { 'Content-Disposition': 'attachment; filename="night-test.pdf"', 'Content-Type': 'application/pdf' },
  }));
  const pdf = page.waitForEvent('download', { timeout: 8000 });
  await view.getByRole('button', { name: 'PDF' }).click();
  expect((await pdf).suggestedFilename()).toBe('night-test.pdf');

  await toToday.click();
  await expect(actions).toHaveAttribute('aria-expanded', 'false');
  await expect(toToday).toHaveCount(0);
});

async function showShiftActions(page, report) {
  await page.route('**/api/night/today', route => route.fulfill({ json: { available: true, report } }));
  const view = await openNight(page);
  await view.getByRole('button', { name: 'Действия', exact: true }).click();
  return view;
}

test('отмена закрытия оставляет ночную смену открытой', async ({ page }) => {
  const report = await nightFixture(page);
  markShiftOpen(report);
  const requests = [];
  await page.route(`**/api/night/reports/${report.id}/close`, route => {
    requests.push(route.request().method());
    return route.abort();
  });
  const view = await showShiftActions(page, report);
  await view.getByRole('button', { name: 'Закрыть смену', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Закрыть ночную смену?' });
  await dialog.getByRole('button', { name: 'Отмена' }).click();

  await expect(dialog).toBeHidden();
  await expect(view.locator('.ro-banner')).toHaveCount(0);
  await expect(view.getByRole('button', { name: 'Закрыть смену', exact: true })).toBeVisible();
  expect(requests).toEqual([]);
});

for (const incomplete of [false, true]) {
  test(`ночная смена закрывается ${incomplete ? 'после подтверждения неполного итога' : 'с полным итогом'}`, async ({ page }) => {
    const report = await nightFixture(page);
    markShiftOpen(report);
    if (!incomplete) {
      report.cars_step_done = true;
      for (const area of report.areas) Object.assign(area, { status: 'done', status_title: 'закрыта' });
      for (const counts of [report.progress, ...report.zones]) {
        Object.assign(counts, { done: counts.done + counts.free + counts.taken, free: 0, taken: 0 });
      }
    } else {
      report.cars_step_done = false;
    }
    const resultTitle = incomplete ? 'неполный' : 'полный';
    const warning = 'Смена будет неполной (шаг «Проверка электрокаров» не завершён). Закрыть всё равно?';
    const requests = [];
    await page.route(`**/api/night/reports/${report.id}/close`, route => {
      const request = route.request();
      const body = request.postDataJSON();
      requests.push({ method: request.method(), body });
      if (incomplete && body.force_unanswered === false) {
        return route.fulfill({ status: 409, json: { detail: { message: warning, unanswered: 0 } } });
      }
      Object.assign(report, { status: 'closed', readonly: true, closed_at: report.deadline,
        close_reason: 'manual', result: incomplete ? 'partial' : 'full', result_title: resultTitle });
      return route.fulfill({ json: { report } });
    });
    const view = await showShiftActions(page, report);
    await view.getByRole('button', { name: 'Закрыть смену', exact: true }).click();
    await page.getByRole('dialog', { name: 'Закрыть ночную смену?' })
      .getByRole('button', { name: 'Закрыть смену', exact: true }).click();

    const expected = [{ method: 'POST', body: { force_unanswered: false } }];
    if (incomplete) {
      const dialog = page.getByRole('dialog', { name: 'Смена будет неполной' });
      await expect(dialog).toContainText(warning);
      await expect(view.locator('.ro-banner')).toHaveCount(0);
      expect(requests).toEqual(expected);
      await dialog.getByRole('button', { name: 'Закрыть всё равно' }).click();
      expected.push({ method: 'POST', body: { force_unanswered: true } });
    }
    await expect(page.locator('.toast.ok')).toContainText('Смена закрыта');
    await expect(view.locator('.ro-banner')).toContainText(`итог: ${resultTitle}`);
    expect(requests).toEqual(expected);
  });
}

test('переоткрытие смены возвращает возможность закрыть её вручную', async ({ page }) => {
  const report = await nightFixture(page);
  const path = `**/api/night/reports/${report.id}/reopen`;
  await page.route(path, route => {
    markShiftOpen(report, report.deadline);
    return route.fulfill({ json: { report } });
  });
  const view = await showShiftActions(page, report);
  await expect(view.locator('.ro-banner')).toBeVisible();
  await view.locator('#night-reopen').click();
  const request = page.waitForRequest(path);
  await page.getByRole('dialog', { name: 'Переоткрыть смену?' })
    .getByRole('button', { name: 'Переоткрыть', exact: true }).click();

  expect((await request).method()).toBe('POST');
  await expect(page.locator('.toast.ok')).toContainText('Смена переоткрыта');
  await expect(view.locator('.ro-banner')).toHaveCount(0);
  await expect(view.locator('#night-sub')).toContainText('переоткрыта вручную — автозакрытие отключено');
  await expect(view.getByRole('button', { name: 'Закрыть смену', exact: true })).toBeVisible();
});

for (const action of [
  { endpoint: 'close', button: '#night-close', title: 'Закрыть ночную смену?', confirm: 'Закрыть смену',
    detail: 'Отчёт уже закрыт' },
  { endpoint: 'reopen', button: '#night-reopen', title: 'Переоткрыть смену?', confirm: 'Переоткрыть',
    detail: 'Отчёт не закрыт — переоткрывать нечего' },
]) {
  test(`отказ «${action.confirm}» показывает ошибку и оставляет текущий экран смены`, async ({ page }) => {
    const report = await nightFixture(page);
    if (action.endpoint === 'close') markShiftOpen(report);
    await page.route(`**/api/night/reports/${report.id}/${action.endpoint}`,
      route => route.fulfill({ status: 409, json: { detail: action.detail } }));
    const view = await showShiftActions(page, report);
    await view.locator(action.button).click();
    await page.getByRole('dialog', { name: action.title })
      .getByRole('button', { name: action.confirm, exact: true }).click();

    await expect(page.locator('.toast.err')).toContainText(action.detail);
    await expect(view.locator('.ro-banner')).toHaveCount(action.endpoint === 'reopen' ? 1 : 0);
    await expect(view.locator(action.button)).toBeVisible();
    await expect(page.getByRole('dialog', { name: 'Смена будет неполной' })).toHaveCount(0);
  });
}

for (const media of [
  { type: 'photo', label: 'Добавить фото', name: 'check.png', mimeType: 'image/png', toast: 'Фото добавлено',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j0xkAAAAASUVORK5CYII=', 'base64') },
  { type: 'video', label: 'Снять видео', name: 'check.mp4', mimeType: 'video/mp4', toast: 'Видео добавлено',
    buffer: Buffer.from('00000018667479706d703432000000006d70343269736f6d', 'hex') },
]) {
  test(`ночной чек-лист добавляет ${media.type === 'photo' ? 'фото' : 'видео'} после отказа загрузки`, async ({ page }) => {
    const { area, report, resume, view } = await resumeFixture(page);
    const item = area.items[0];
    item.photos = [];
    const path = `**/api/night/items/${item.id}/photo`;
    const url = '/api/photos/90001/file';
    const detail = 'Файл превышает допустимый размер';
    const filename = `retry-${media.name}`;
    const photo = { id: 90001, url, media_type: media.type };
    await page.route(`**${url}`, route => route.fulfill({ contentType: media.mimeType, body: media.buffer }));
    await page.route(path, route => {
      if (!route.request().postDataBuffer().includes(Buffer.from(`filename="${filename}"`))) {
        return route.fulfill({ status: 413, json: { detail } });
      }
      item.photos = [{ ...photo, filename, size: media.buffer.length, missing: false,
        uploaded_by_name: 'Дежурный', created_at: report.deadline }];
      return route.fulfill({ json: { ok: true, photo } });
    });
    await resume.click();
    const row = view.locator(`[data-item="${item.id}"]`);
    const input = row.getByLabel(media.label);
    await input.setInputFiles({ name: media.name, mimeType: media.mimeType, buffer: media.buffer });
    await expect(page.locator('.toast.err')).toContainText(detail);
    await expect(row.locator('.thumb')).toHaveCount(0);
    await expect(input).toBeEnabled();

    const retry = page.waitForRequest(path);
    await input.setInputFiles({ name: filename, mimeType: media.mimeType, buffer: media.buffer });
    const request = await retry;
    expect(request.method()).toBe('POST');
    expect(request.headers()['content-type']).toMatch(/^multipart\/form-data; boundary=/);
    expect(request.postDataBuffer().includes(Buffer.from(`name="file"; filename="${filename}"`))).toBe(true);
    expect(request.postDataBuffer().includes(media.buffer)).toBe(true);
    await expect(page.locator('.toast.ok')).toContainText(media.toast);
    const preview = row.getByTitle(filename, { exact: true });
    await expect(preview).toHaveAttribute('href', url);
    await expect(preview.locator(media.type === 'photo' ? 'img' : 'video')).toHaveAttribute('src', url);
  });
}

test('запоздалый ответ текущей смены не заменяет открытый архив', async ({ page }) => {
  const report = await nightFixture(page);
  const area = report.areas.find(a => a.zone_id && a.status === 'free');
  await openShift(page, report, area, null);
  const view = await openNight(page);

  let release;
  const responseGate = new Promise(resolve => { release = resolve; });
  const todayPath = '**/api/night/today';
  await page.route(todayPath, async route => {
    await responseGate;
    await route.fulfill({ json: { available: true, report } });
  }, { times: 1 });

  const refresh = page.waitForRequest(todayPath, { timeout: 8000 });
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await refresh;
  try {
    await view.getByRole('button', { name: 'Действия', exact: true }).click();
    await view.getByRole('button', { name: 'Архив' }).click();
    await page.locator(`#modal [data-open="${report.id}"]`).click();
    const result = view.locator('.ro-banner');
    await expect(result).toBeVisible();

    const delayed = page.waitForResponse(todayPath, { timeout: 8000 });
    release();
    await (await delayed).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(result).toBeVisible();
  } finally {
    release();
  }
});
