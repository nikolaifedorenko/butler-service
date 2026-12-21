import { execFileSync } from 'node:child_process';
import { mkdir, writeFile } from 'node:fs/promises';
import { expect } from './fixtures.mjs';

const prototype = new URL('../docs/prototypes/hotel-plan/grand-fund-v2.html', import.meta.url);
const sizes = [
  ['desktop', { width: 1440, height: 900 }],
  ['mobile', { width: 390, height: 844 }],
];
const screens = [
  ['home', 'Начало', 'В приложении по решению владельца убрана иллюстрация отеля. Показаны версия и дата черновика.'],
  ['directories', 'Типы и категории', 'Типы общие для всех версий. Категории относятся к черновику.'],
  ['tree', 'Структура отеля', 'В приложении разделы привязаны к версии фонда.'],
  ['features', 'Особенности', 'Прежние особенности без группы доступны отдельно. В V2 они собраны в одну карточку.'],
  ['add', 'Добавление номеров', 'Категории и особенности получены с сервера.'],
  ['excel', 'Импорт Excel', 'Различаются форматы файлов. В приложении импорт доступен после завершения работы с черновиком.'],
  ['units', 'Номерной фонд', 'В приложении есть дополнительные фильтры, операции с сериями и история изменений. Три графических вида отложены.'],
  ['review', 'Проверка и публикация', 'Приложение учитывает брони и дату версии.'],
];

const emptyWorkbook = `
import datetime
import sys
from app.modules.exchange.adapters import csv_text, xlsx
from app.modules.exchange.application import tables
from app.modules.fund.application.fund_xlsx import export_fund
from app.modules.fund.domain.snapshots import FundSnapshot

tables.configure(xlsx, csv_text.write)
snapshot = FundSnapshot(1, datetime.date.fromisoformat(sys.argv[1]), {}, {}, {})
sys.stdout.buffer.write(export_fund(snapshot, []))
`;

async function testFund(page) {
  const base = '/api/stays/fund';
  expect(new URL(page.url()).hostname).toBe('127.0.0.1');
  const csrf = (await page.context().cookies()).find(c => c.name === 'tt_csrf');
  const headers = { 'X-CSRF-Token': decodeURIComponent(csrf.value) };
  async function request(path, options = {}) {
    const response = await page.request.fetch(base + path, { ...options, headers });
    await expect(response).toBeOK();
    return response.json();
  }
  const versions = await request('/versions');
  expect(versions.some(v => v.status === 'draft')).toBe(false);
  const date = await page.evaluate(() => new Intl.DateTimeFormat('en-CA').format(new Date()));
  const draft = await request('/import', {
    method: 'POST',
    multipart: {
      valid_from: date,
      file: {
        name: 'empty.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        buffer: execFileSync('python3', ['-c', emptyWorkbook, date]),
      },
    },
  });
  const snapshot = () => request('/snapshot?version_id=' + draft.id);
  const empty = await snapshot();
  expect(empty).toMatchObject({ groups: [], categories: [], units: [], version: { status: 'draft', rev: draft.rev } });

  async function populate() {
    const post = (path, data) => request(path, { method: 'POST', data });
    const group = await post('/flag-groups', {
      title: 'Вид из окна', symbol: '☀', multiple: false, required: false, show: true, color: '#376789',
    });
    const park = await post('/flags', { group_id: group.id, title: 'Вид на парк' });
    const garden = await post('/flags', { group_id: group.id, title: 'Вид на сад' });
    let rev = draft.rev;
    async function add(path, data) {
      const result = await post('/draft/' + path, { draft_id: draft.id, rev, ...data });
      rev = result.rev;
      return result.id;
    }
    const kind_id = empty.kinds.find(k => !k.archived && k.title === 'номер').id;
    const deluxe = await add('categories', { kind_id, code: 'DLX', title: 'Делюкс', weight: 1 });
    const suite = await add('categories', { kind_id, code: 'STE', title: 'Люкс', weight: 2, escorted: true });
    const wing = await add('groups', { title: 'Главный корпус' });
    const group_id = await add('groups', { title: 'Западное крыло', parent_id: wing });
    const labels = ['201', '202', '203', '204', '205', '206'];
    for (const [i, label] of labels.entries()) {
      await add('units', { label, group_id, floor: '2', category_id: i < 4 ? deluxe : suite,
        flags: [i % 2 ? park.id : garden.id], area: i < 4 ? 32 : 55, bedrooms: 1, capacity: 2 });
    }
    const full = await snapshot();
    expect(full.version).toMatchObject({ id: draft.id, rev });
    expect(full.units.map(u => u.label)).toEqual(labels);
    expect(full.categories.map(c => c.code)).toEqual(['DLX', 'STE']);
    expect(full.groups.map(g => g.title)).toEqual(['Главный корпус', 'Западное крыло']);
    return full;
  }
  return { empty, populate };
}

// V2 хранит идентификаторы строками, а типы и особенности связывает по названию.
function referenceData(s) {
  const title = (items, id) => items.find(item => item.id === id).title;
  const flags = id => s.flags.filter(f => !f.archived && f.group_id === id).map(f => f.title);
  const groups = s.flag_groups.map(g => ({
    name: g.title, symbol: g.symbol, multi: g.multiple, required: g.required,
    order: g.sort_order, color: g.color, show: g.show, items: flags(g.id),
  }));
  if (flags(null).length) groups.push({ name: 'Без группы', symbol: '◇', multi: true, show: true,
    color: '#696146', order: 1000, items: flags(null) });
  return {
    date: s.version.valid_from, live: false, groups,
    types: s.categories.length ? s.kinds.filter(k => !k.archived).map(k => k.title) : [],
    cats: s.categories.map((c, i) => ({ id: String(c.id), name: c.title, type: title(s.kinds, c.kind_id),
      weight: c.weight, code: c.code, escort: c.escorted, color: ['#406481', '#b37741'][i] })),
    nodes: s.groups.map(g => ({ id: String(g.id), parent: String(g.parent_id ?? ''), name: g.title, escort: g.escorted })),
    rooms: s.units.map(u => ({ id: String(u.id), name: u.label, cat: String(u.category_id),
      node: String(u.group_id ?? ''), floor: u.floor, area: u.area, beds: u.bedrooms, guests: u.capacity,
      features: u.flags.map(id => title(s.flags, id)).join(', ') })),
  };
}

async function prepare(page, size) {
  await page.mouse.move(0, 0);
  const metrics = await page.evaluate(async () => {
    const heading = document.querySelector('.fund-v2') ? 'Playfair Display' : 'Playfair';
    for (const family of ['Manrope', heading]) {
      const loaded = await document.fonts.load('600 16px "' + family + '"', 'Номерной фонд');
      if (!loaded.length) throw Error('Не загружен шрифт ' + family);
    }
    await document.fonts.ready;
    window.scrollTo({ left: 0, top: 0, behavior: 'instant' });
    for (const el of document.querySelectorAll('*')) {
      if (el.scrollTop || el.scrollLeft) el.scrollTo({ left: 0, top: 0, behavior: 'instant' });
    }
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return { width: innerWidth, height: innerHeight, scale: visualViewport.scale,
      ratio: devicePixelRatio, x: scrollX, y: scrollY, fonts: document.fonts.status };
  });
  expect(metrics).toEqual({ ...size, scale: 1, ratio: 1, x: 0, y: 0, fonts: 'loaded' });
}

async function pairs(ref, app, out, kind, size, snapshot, rows) {
  const pages = [ref, app];
  await Promise.all(pages.map(p => p.setViewportSize(size)));
  const data = referenceData(snapshot);
  await ref.evaluate(d => localStorage.setItem('grand.fund.v2.1', JSON.stringify(d)), data);
  await ref.reload();
  await expect(ref.locator('aside button')).toHaveCount(8);
  const appTab = key => app.locator(`[data-fund-tab="${key}"]`);
  await expect(appTab('home')).toBeVisible();

  async function shoot(key, title, note, preview = false) {
    await Promise.all(pages.map(p => prepare(p, size)));
    if (preview && kind === 'mobile') {
      const anchors = [ref.locator('#preview'), app.locator('#series-summary')];
      const boxes = await Promise.all(anchors.map(a => a.boundingBox()));
      const limits = await Promise.all(pages.map(p => p.evaluate(() => {
        const host = document.querySelector('.fund-v2') ?? document.scrollingElement;
        return host.scrollHeight - host.clientHeight;
      })));
      const top = Math.max(0, Math.min(...limits, ...boxes.map(box => Math.floor(box.y) - 90)));
      await Promise.all(pages.map(p => p.evaluate(y => {
        const host = document.querySelector('.fund-v2') ?? document.scrollingElement;
        host.scrollTo({ top: y, behavior: 'instant' });
        if (host.scrollTop !== y) throw Error('Не удалось выровнять прокрутку');
      }, top)));
      for (const anchor of anchors) await expect(anchor).toBeInViewport();
    }
    const name = `fund-${kind}-${key}`;
    await Promise.all(pages.map((p, i) => p.screenshot({
      path: `${out}/${name}-${i ? 'app' : 'v2'}.png`, animations: 'disabled', caret: 'hide',
    })));
    rows.push({ kind, name, title, note });
  }

  if (!snapshot.units.length) {
    await expect(appTab('home')).toHaveAttribute('aria-current', 'page');
    await shoot('empty', 'Пустой фонд', 'В обоих вариантах нет категорий, разделов и номеров. Общие типы в приложении сохраняются.');
    return;
  }

  const button = name => ref.getByRole('button', { name, exact: true });
  async function dialog(key, title, trigger, selector, note) {
    await trigger.click();
    await app.locator(selector).first().click();
    await expect(ref.locator('dialog')).toBeVisible();
    await expect(app.getByRole('dialog')).toBeVisible();
    if (key === 'publish') await expect(app.locator('#fp-alloc')).toBeAttached();
    await shoot(key, title, note);
    await Promise.all(pages.map(p => p.keyboard.press('Escape')));
    await expect(ref.locator('dialog')).toBeHidden();
    await expect(app.getByRole('dialog')).toBeHidden();
  }

  for (const [index, [key, title, note]] of screens.entries()) {
    await ref.locator('aside button').nth(index).click();
    await expect(ref.locator('#bar b')).toHaveText(title);
    await appTab(key).click();
    await expect(appTab(key)).toHaveAttribute('aria-current', 'page');
    if (key === 'units') await expect(app.locator(`[data-fund-edit="${snapshot.units[0].id}"]`)).toBeVisible();
    if (key === 'add') {
      for (const [p, start, end] of [[ref, '#bulk [name=a]', '#bulk [name=b]'],
        [app, '[data-fund-series-form] [name=start]', '[data-fund-series-form] [name=end]']]) {
        await p.locator(start).fill('101');
        await p.locator(end).fill('130');
      }
      await expect(app.locator('#series-summary')).toContainText('30 из 30');
    }
    await shoot(key, title, note);
    if (key === 'directories') {
      await dialog('type', 'Новый тип', button('Тип'), '#fund-kind-add', 'Изменение типа сразу доступно всем версиям.');
      await dialog('category', 'Новая категория', button('+ Категория'), '#fund-cat-add',
        'В серверной модели нет отдельного поля цвета категории.');
    }
    if (key === 'tree') {
      await dialog('section', 'Новый раздел', button('Раздел'), '#fund-node-add',
        'Приложение проверяет вложенность разделов на сервере.');
    }
    if (key === 'features') {
      await dialog('group', 'Новая группа', button('Группа'), '#fund-feature-step [data-new-group]',
        'Настройки группы меняются во всём фонде.');
      await dialog('feature', 'Новая особенность', button('+ Особенность').first(), '#fund-feature-step [data-new-feature]',
        'Особенности сохраняются в общем справочнике.');
    }
    if (key === 'add') {
      for (const [p, selector] of [[ref, '[data-num]'], [app, '[data-series-item]']]) {
        await p.locator(selector).nth(2).click();
        await p.locator(selector).nth(5).click({ modifiers: ['Shift'] });
        await expect(p.locator(selector + '[aria-pressed=false]')).toHaveCount(4);
      }
      await shoot('exclude', 'Исключения', 'С Shift исключены номера 103–106. Выбрано 26 из 30.', true);
      for (const [p, start, end] of [[ref, '#bulk [name=a]', '#bulk [name=b]'],
        [app, '[data-fund-series-form] [name=start]', '[data-fund-series-form] [name=end]']]) {
        await p.locator(end).fill('210');
        await p.locator(start).fill('201');
      }
      await expect(ref.locator('#preview')).toContainText('Повторяются');
      await expect(app.locator('#series-save')).toBeDisabled();
      await expect(app.locator('#series-preview')).toContainText(/повтор|уже есть|дубл/i);
      await shoot('error', 'Ошибка добавления', 'Номера 201–206 уже есть в черновике.', true);
    }
    if (key === 'units') {
      await dialog('room', 'Карточка номера 201', button('201'), `[data-fund-edit="${snapshot.units[0].id}"]`,
        'В приложении нет выбора стороны для развёртки этажа.');
      await button('201').click();
      await dialog('split', 'Разделение номера 201', button('Разделить'), `[data-fund-split="${snapshot.units[0].id}"]`,
        'В приложении можно задать категорию для каждой части.');
      await button('Выбрать несколько').click();
      for (const unit of snapshot.units.slice(0, 2)) {
        await button(unit.label).click();
        await app.locator(`[data-fund-pick="${unit.id}"]`).check();
      }
      await dialog('mass', 'Изменение номеров 201 и 202', button('Изменить · 2'), '#fund-edit-selected',
        'Приложение сохраняет категорию и особенности одной операцией.');
      await dialog('merge', 'Объединение номеров 201 и 202', button('Объединить'), '#fund-merge',
        'В приложении сохраняется история объединения.');
    }
    if (key === 'review') {
      await dialog('publish', 'Перед публикацией', button('Опубликовать в прототипе'), '#fund-review .btn-primary',
        'Сервер проверяет влияние на действующие брони. Подтверждение не отправлялось.');
    }
  }
}

function gallery(rows) {
  return `<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Фонд · Сравнение с V2</title>
<style>
body{margin:0;background:#f4f5f7;color:#20384c;font:16px/1.5 system-ui}
main,nav{max-width:2900px;margin:auto;padding:0 3vw}
nav{position:sticky;top:0;background:#20384c;padding-block:12px}
nav a{color:white;margin-right:24px}h2,article{scroll-margin:70px}
article{margin:2rem auto 4rem}h3{margin:0}p{margin:.4em 0 1em}
div{display:grid;grid-template-columns:1fr 1fr;gap:1.2vw}
img{display:block;width:100%;height:auto;margin-top:8px;box-shadow:0 2px 12px #20384c20}
.mobile{max-width:820px}a{color:inherit}
</style>
<nav><a href="#desktop">Компьютер</a><a href="#mobile">Телефон</a></nav><main>
<h1>Настройка номерного фонда</h1>
<p>Слева исходный V2, справа тестовое приложение. Нажмите на снимок, чтобы открыть его в исходном размере.</p>
${sizes.map(([kind, size]) => `<section><h2 id="${kind}">${kind === 'desktop' ? 'Компьютер' : 'Телефон'} · ${size.width} × ${size.height}</h2>
${rows.filter(row => row.kind === kind).map(({ name, title, note }) =>
    `<article class="${kind}" id="${name}"><h3>${title}</h3><p>${note}</p><div>${['v2', 'app'].map(side =>
      `<a href="${name}-${side}.png">${side === 'v2' ? 'V2' : 'Приложение'}<img loading="lazy" width="${size.width}" height="${size.height}" src="${name}-${side}.png" alt="${title}"></a>`).join('')}</div></article>`).join('')}</section>`).join('')}
</main></html>`;
}

export async function captureFundParity(browser, app, out) {
  await mkdir(out, { recursive: true });
  const context = await browser.newContext({
    colorScheme: 'light', reducedMotion: 'reduce', locale: 'ru-RU', timezoneId: 'Europe/Moscow', deviceScaleFactor: 1,
  });
  try {
    const ref = await context.newPage();
    await ref.goto(prototype.href);
    const fund = await testFund(app);
    const rows = [];
    for (const empty of [true, false]) {
      const data = empty ? fund.empty : await fund.populate();
      for (const [kind, size] of sizes) {
        const response = app.waitForResponse(r => r.url().endsWith('/fund/snapshot?version_id=' + data.version.id));
        if (!rows.length) await app.goto('/#/settings/stays_fund');
        else await app.reload();
        expect(await (await response).json()).toEqual(data);
        await pairs(ref, app, out, kind, size, data, rows);
      }
    }
    expect(rows).toHaveLength(21 * sizes.length);
    await writeFile(`${out}/fund-v2.html`, gallery(rows));
  } finally {
    await context.close();
  }
}
