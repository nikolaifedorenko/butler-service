import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

async function setup(page, configure = () => {}) {
  await login(page, 'admin');
  const version = { id: 4, rev: 7, status: 'draft', valid_from: '2099-01-01' };
  const snapshot = {
    version,
    groups: [{ id: 8, path: [8], title: 'Корпус' }],
    categories: [{ id: 3, code: 'A', title: 'Люкс', kind_id: 1 }],
    kinds: [{ id: 1, title: 'Номер' }],
    units: [11, 12, 21].map(id => ({ id, label: String(id), group_id: 8, category_id: 3,
      path: [8], floor: String(id)[0], flags: id === 11 ? [] : [1], area: null, bedrooms: 0,
      capacity: null, linked_unit_id: null })),
    flag_groups: [{ id: 5, title: 'Вид из окна', required: true, multiple: false, show: true, symbol: 'В', color: '#123456' }],
    flags: ['Сад', 'Парк'].map((title, i) => ({ id: i + 1, title, color: '#123456', group_id: 5 })),
  };
  const diff = { units: [], groups: [], flags: [], categories: [] };
  const versions = [version];
  configure(snapshot, diff, versions);
  const writes = [];
  await page.route('**/api/stays/fund**', route => {
    const req = route.request();
    if (req.method() === 'POST' && req.url().endsWith('/fund/draft')) {
      const body = req.postDataJSON();
      snapshot.version = { id: 5, status: 'draft', rev: 1, valid_from: body.valid_from };
      versions.push(snapshot.version);
      return route.fulfill({ json: snapshot.version });
    }
    if (req.method() === 'PUT') {
      writes.push(req.postDataJSON());
      Object.assign(snapshot.units[0], writes.at(-1));
      return route.fulfill({ json: { rev: ++version.rev } });
    }
    const paths = {
      '/versions': versions, '/snapshot': snapshot, '': {},
      '/draft/diff': diff,
    };
    return route.fulfill({ json: paths[new URL(req.url()).pathname.slice('/api/stays/fund'.length)] });
  });
  await page.goto('/#/settings/stays_fund');
  await expect(page.locator('#fund-view')).toHaveValue(version.status === 'draft' ? 'draft' : 'current');
  return writes;
}

test('мастер ведёт к исправлению обязательной особенности и сохраняет параметры номера', async ({ page }) => {
  const writes = await setup(page);
  await page.locator('#fund-manual').click();
  await expect(page.locator('#fund-kind-add')).toBeVisible();
  for (const selector of ['#fund-tree-step', '#fund-feature-step', '#series-save', '#fund-search', '#fund-review']) {
    await page.locator('#fund-next').click();
    await expect(page.locator(selector)).toBeVisible();
  }
  await expect(page.locator('#fund-review')).toContainText('Вид из окна');
  await page.locator('[data-fund-fix="11"]').click();
  await page.locator('[data-fu-flag="1"]').check();
  await page.locator('[data-fu-flag="2"]').check();
  await expect(page.locator('[data-fu-flag="1"]')).not.toBeChecked();
  await page.locator('#fu-area').fill('32.5');
  await page.locator('#fu-capacity').fill('3');
  await expect(page.locator('#fu-link option')).toHaveCount(2);
  await page.locator('#fu-link').selectOption('12');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('[data-fund-fix]')).toHaveCount(0);
  expect(writes).toEqual([expect.objectContaining({ flags: [2], area: 32.5, bedrooms: 0,
    capacity: 3, linked_unit_id: 12, rev: 7, draft_id: 4 })]);
});

test('фильтры списка ограничивают выбор и сбрасываются вместе с ним', async ({ page }) => {
  await setup(page);
  await page.locator('[data-fund-tab=units]').click();
  await page.locator('#fund-floor').selectOption('1');
  await expect(page.locator('[data-fund-unit]')).toHaveCount(2);
  await page.locator('#fund-search').fill('21');
  await expect(page.getByRole('cell', { name: 'Объектов в узле нет' })).toHaveAttribute('colspan', '8');
  await page.locator('#fund-search').fill('12');
  await expect(page.locator('[data-fund-unit]')).toHaveCount(1);
  await page.locator('[data-fund-pick="12"]').check();
  await expect(page.locator('#fund-move')).toBeEnabled();
  await page.locator('#fund-reset-filters').click();
  await expect(page.locator('[data-fund-unit]')).toHaveCount(3);
  await expect(page.locator('#fund-move')).toBeDisabled();
  await expect(page.locator('#fund-floor')).toHaveValue('');
  await page.locator('#fund-category').selectOption('3');
  await page.locator('#fund-flag').selectOption('1');
  await expect(page.locator('[data-fund-unit]')).toHaveCount(2);
});

test('перенос на другой этаж требует явного снятия двери, очистка передаёт null', async ({ page }) => {
  const writes = await setup(page, snapshot => {
    Object.assign(snapshot.units[0], { area: 47.2, linked_unit_id: 12 });
    snapshot.units[1].linked_unit_id = 11;
  });
  await page.locator('[data-fund-tab=units]').click();
  await page.locator('[data-fund-edit="11"]').click();
  await expect(page.locator('#fu-link')).toHaveValue('12');
  await page.locator('#fu-area').fill('0');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#toast-host')).toContainText('положительную площадь');
  await page.locator('#fu-area').clear();
  await page.locator('#fu-floor').fill('2');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#toast-host')).toContainText('снимите связь');
  await page.locator('#fu-link').selectOption('');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#fu-link')).toHaveCount(0);
  expect(writes).toEqual([expect.objectContaining({ floor: '2', area: null, linked_unit_id: null })]);
});

test('скрытая группа доступна при редактировании, ошибки одиночного выбора видны при проверке', async ({ page }) => {
  await setup(page, snapshot => {
    snapshot.flag_groups[0].show = false;
    snapshot.units[0].flags = [1, 2];
  });
  await page.locator('[data-fund-tab=units]').click();
  await expect(page.locator('[data-fund-unit="11"]')).not.toContainText('Парк');
  await page.locator('[data-fund-tab="review"]').click();
  await expect(page.locator('#fund-review')).toContainText('оставьте один вариант');
  await page.locator('[data-fund-fix="11"]').click();
  await expect(page.locator('#modal')).toContainText('Парк');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#toast-host')).toContainText('Уточните выбор');
  await page.locator('[data-fu-flag="1"]').check();
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('[data-fund-fix]')).toHaveCount(0);
});

test('из списка открываются все три режима серии, из мастера доступна одиночная карточка', async ({ page }) => {
  await setup(page);
  await page.locator('[data-fund-tab=units]').click();
  await expect(page.locator('#fund-series')).toBeAttached();
  await expect(page.locator('#fund-series')).toBeHidden();
  await expect(page.locator('#fund-edit-selected')).toBeHidden();
  await page.getByText('Операции с сериями', { exact: true }).click();
  for (const [button, name] of [['series', 'category'], ['copy', 'source'], ['assign', 'action']]) {
    await page.locator('#fund-' + button).click();
    await expect(page.locator('#modal [name=' + name + ']')).toBeVisible();
    await page.locator('#modal').getByText('Отмена', { exact: true }).click();
  }
  await page.locator('#fund-tab-body').getByRole('button', { name: '+ Номера', exact: true }).click();
  await expect(page.locator('[data-fund-tab="add"]')).toHaveAttribute('aria-current', 'page');
  await page.locator('#fund-unit-add').click();
  await expect(page.locator('#fu-area')).toHaveValue('');
  await expect(page.locator('#fu-link')).toHaveValue('');
});

test('при снятии последней отметки перенос не открывает устаревший список', async ({ page }) => {
  await setup(page);
  await page.locator('[data-fund-tab=units]').click();
  const pick = page.locator('[data-fund-pick="11"]');
  const move = page.locator('#fund-move');
  await pick.check();
  await expect(move).toBeEnabled();
  const gate = Promise.withResolvers();
  const url = '**/api/stays/fund/versions';
  await page.route(url, async route => {
    await gate.promise;
    await route.fallback();
  });
  try {
    await Promise.all([page.waitForRequest(url), pick.uncheck()]);
    await move.press('Enter');
    await expect(page.locator('#toast-host')).toContainText('Отметьте хотя бы один объект');
    await expect(page.locator('#fu-group')).toHaveCount(0);
  } finally { gate.resolve(); }
  await expect(move).toBeDisabled();
});

test('дерево подставляет выбранного родителя, перенос связанного объекта остаётся заблокирован', async ({ page }) => {
  const writes = await setup(page, snapshot => {
    snapshot.units[0].linked_unit_id = 12;
    snapshot.units[1].linked_unit_id = 11;
  });
  await page.locator('[data-fund-tab="tree"]').click();
  await page.locator('[data-fund-node="8"]').click();
  await page.getByRole('button', { name: 'Добавить вложенный узел' }).click();
  await expect(page.locator('#fg-parent')).toHaveValue('8');
  await page.keyboard.press('Escape');
  await page.locator('[data-fund-tab="units"]').click();
  await page.locator('[data-fund-pick="11"]').check();
  await page.locator('#fund-move').click();
  await page.locator('#fu-group').selectOption('');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#toast-host')).toContainText('Перед переносом снимите связь');
  expect(writes).toEqual([]);
});

test('проверка пустого черновика передаёт ревизию на серверный предпросмотр', async ({ page }) => {
  await setup(page, snapshot => {
    snapshot.units = [];
    delete snapshot.flag_groups;
  });
  await page.route('**/api/stays/fund/draft/publish?preview=1', r =>
    r.fulfill({ status: 422, json: { detail: 'Проверьте данные' } }));
  await page.locator('[data-fund-tab="features"]').click();
  await expect(page.locator('#fund-feature-step')).toBeVisible();
  await page.locator('[data-fund-tab="review"]').click();
  await expect(page.locator('#fund-review')).toContainText('В этой версии нет объектов');
  const [request] = await Promise.all([page.waitForRequest('**/api/stays/fund/draft/publish?preview=1'),
    page.locator('#fund-review button').click()]);
  expect(request.postDataJSON()).toMatchObject({ draft_id: 4, rev: 7 });
  await expect(page.locator('#fp-out')).toContainText('Проверьте данные');
});

test('опубликованная версия доступна для проверки, дата нужна только при первой правке версии', async ({ page }) => {
  await setup(page, snapshot => {
    Object.assign(snapshot.version, { status: 'published', valid_from: '2020-01-01' });
    snapshot.flag_groups.push({ id: 6, title: 'Удобства', multiple: true, required: false });
  });
  await page.locator('[data-fund-tab="tree"]').click();
  await expect(page.locator('#fund-tree-step')).toBeVisible();
  await expect(page.locator('#fund-tree-step #fund-node-add, #fund-tree-step [data-add-inside]')).toHaveCount(0);
  await page.locator('[data-fund-tab="features"]').click();
  await expect(page.locator('#fund-feature-step')).toContainText('Удобства');
  await page.locator('[data-fund-tab="add"]').click();
  await expect(page.locator('#fund-tab-body')).toContainText('Добавление номеров');
  await expect(page.locator('#fund-unit-add')).toHaveCount(0);
  await page.locator('[data-fund-tab="review"]').click();
  await expect(page.locator('#fund-review')).toContainText('выберите особенность');
  await expect(page.locator('#fund-review button')).toHaveCount(0);
  await page.locator('[data-fund-tab="directories"]').click();
  await expect(page.locator('[data-fund-cat="3"]')).toBeVisible();
  await expect(page.locator('#fund-cat-add')).toHaveCount(0);
  await page.locator('#fund-new-draft').click();
  await expect(page.locator('#fd-date')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('[data-fund-tab=home]').click();
  await page.locator('#fund-manual').click();
  await expect(page.locator('#fund-kind-add')).toBeVisible();
  await expect(page.locator('#fd-date')).toHaveCount(0);
  await page.locator('[data-start-category]').click();
  await page.locator('#fd-date').fill('2099-03-01');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#fund-view')).toHaveValue('draft');
  await expect(page.locator('#fund-kind-add')).toBeVisible();
  await expect(page.locator('#fund-draft-bar')).toContainText('01.03.2099');
});

test('у смежных объектов без этажа проверяются дверь, вместимость и пустая обязательная группа', async ({ page }) => {
  const writes = await setup(page, (snapshot, diff) => {
    snapshot.units[0].floor = snapshot.units[1].floor = '';
    Object.assign(snapshot.units[0], { capacity: 5, linked_unit_id: 12 });
    snapshot.units[1].linked_unit_id = 11;
    snapshot.flag_groups.push({ id: 6, title: 'Кровати', multiple: true, required: true });
    diff.units.push({ id: 11, kind: 'changed', before: { label: '11', linked_unit_id: null },
      after: { label: '11', linked_unit_id: 12 } });
  });
  await page.locator('[data-fund-tab=units]').click();
  await page.locator('#fund-tools > summary').click();
  await page.locator('#fund-draft-bar summary').click();
  await expect(page.locator('#fund-draft-bar')).toContainText('смежный объект: — → 12');
  const row = page.locator('[data-fund-unit="11"]');
  await expect(row).toContainText('Мест · 5');
  await expect(row).toContainText('Дверь ↔ 12');
  await page.locator('#fund-floor').selectOption('2');
  await expect(row).toHaveCount(0);
  await page.locator('#fund-reset-filters').click();
  await page.locator('[data-fund-edit="11"]').click();
  await expect(page.locator('#modal')).toContainText('Добавьте варианты');
  await page.locator('#modal [data-save]').click();
  await expect(page.locator('#fu-link')).toHaveCount(0);
  expect(writes).toEqual([expect.objectContaining({ linked_unit_id: 12, floor: '', capacity: 5 })]);
});

test('проверка старой версии без групп и поиск по выведенным объектам без флагов', async ({ page }) => {
  await setup(page, (snapshot, diff) => {
    delete snapshot.flag_groups;
    Object.assign(snapshot.units[1], { group_id: null, path: [] });
    diff.units.push({ id: 44, kind: 'retired', before: { label: 'Старый', category_id: 3, group_id: 8 }, after: {} },
      { id: 11, kind: 'added', from: ['Старый'], after: { label: '11' }, before: {} });
  });
  await page.locator('[data-fund-tab=units]').click();
  await page.locator('#fund-search').fill('старый');
  await expect(page.locator('[data-fund-unit="44"]')).toContainText('выведен');
  await page.locator('#fund-reset-filters').click();
  await expect(page.locator('[data-fund-unit="11"]')).toContainText('из Старый');
  await page.locator('[data-fund-tab="review"]').click();
  await expect(page.locator('#fund-review')).toContainText('Без раздела · 1.');
  await expect(page.locator('#fund-review')).toContainText('Ошибок выбора особенностей нет');
});

test('восемь экранов V2 открываются с главной страницы фонда', async ({ page }) => {
  await setup(page);
  const menu = page.getByRole('navigation', { name: 'Настройка отеля' });
  await expect(menu.locator('button')).toHaveText([
    'Начало', /Типы и категории/, /Структура отеля/, 'Особенности', 'Добавление номеров',
    'Импорт Excel', /Номерной фонд/, 'Проверка и публикация',
  ]);
  await expect(page.locator('#fund-manual')).toBeVisible();
  await expect(page.locator('#fund-tab-body .hero img')).toHaveCount(0);
  await expect(page.locator('#fund-history')).toBeHidden();
  await page.locator('#fund-manual').click();
  await expect(page.locator('#fund-kind-add')).toBeVisible();
  await expect(page.locator('#fund-cat-add')).toBeVisible();
});

test('поиск по названию категории и массовый выбор номеров на этаже', async ({ page }) => {
  await setup(page);
  const content = page.locator('#fund-tab-body');
  const button = name => content.getByRole('button', { name, exact: true });
  await button('Продолжить').click();
  await page.locator('#fund-search').fill('люкс');
  await expect(content.locator('[data-fund-unit]')).toHaveCount(3);
  await page.locator('#fund-floor').selectOption('1');
  const checked = content.locator('[data-fund-pick]:checked');
  await content.getByText('Выбрать несколько', { exact: true }).click();
  await button('Все').click();
  await expect(checked).toHaveCount(2);
  await button('Чётные').click();
  await expect(checked).toHaveAttribute('data-fund-pick', '12');
  await button('Нечётные').click();
  await expect(checked).toHaveAttribute('data-fund-pick', '11');
  await button('Завершить выбор').click();
  await expect(checked).toHaveCount(0);
  await page.locator('[data-fund-pick="11"]').check();
  await page.locator('#fund-edit-selected').click();
  await page.locator('.fund-assignment [name=category]').selectOption('3');
  await page.locator('[data-assignment-save]').click();
  await expect(checked).toHaveCount(0);
  await content.getByLabel('Раздел отеля').selectOption('8');
  await expect(content.locator('[data-fund-unit]')).toHaveCount(3);
  await button('Excel').click();
  await expect(page.locator('#fu-file')).toBeVisible();
  await page.locator('#fund-back').click();
  await expect(page.locator('#series-save')).toBeVisible();
});

for (const [start, to] of [['пустой', 'home'], ['с категориями', 'tree'], ['с разделом', 'directories']]) {
  test('начало настройки — фонд ' + start, async ({ page }) => {
    await setup(page, snap => {
      snap.units = [];
      if (to !== 'tree') snap.categories = [];
      if (to === 'home') snap.groups = [];
    });
    const home = page.locator('#fund-tab-body');
    await expect(home.locator('.hero h1')).toBeVisible();
    await expect(home.locator('.hero img')).toHaveCount(0);
    for (const label of ['Развёртка', 'План этажа', 'Территория']) {
      await home.getByRole('button', { name: new RegExp(label) }).click();
      await expect(page.getByRole('dialog', { name: 'План отеля' })).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.locator('#fund-view')).toHaveValue('draft');
    }
    if (to === 'home') {
      await expect(home.locator('h1')).toContainText('Создайте');
      await page.locator('#fund-upload').click();
      await expect(page.locator('#fu-file')).toBeVisible();
    } else {
      await home.getByText('Продолжить').click();
      await expect(page.locator('[data-fund-tab=' + to + ']')).toHaveAttribute('aria-current', 'page');
    }
  });
}

test('из матрицы флагов открывается карточка выбранного номера с его особенностями', async ({ page }) => {
  await setup(page);
  await page.locator('[data-fund-tab=flags]').click();
  await page.locator('[data-fund-edit="12"]').click();
  await expect(page.locator('#fu-label')).toHaveValue('12');
  await expect(page.locator('[data-fu-flag="1"]')).toBeChecked();
  await expect(page.locator('[data-fu-flag="2"]')).not.toBeChecked();
});

test('нехватка мест при подтверждении удаления версии блокирует повторное удаление', async ({ page }) => {
  await setup(page, (snapshot, diff, versions) => {
    Object.assign(snapshot.version, { status: 'published', valid_from: '2020-01-01' });
    versions.push({ id: 6, rev: 1, status: 'published', valid_from: '2099-03-01' });
  });
  const message = 'После проверки мест не осталось';
  await page.route('**/api/stays/fund/versions/6?published=1*', route => {
    const url = new URL(route.request().url());
    if (url.searchParams.has('preview')) return route.fulfill({ json: { diff: {} } });
    return route.fulfill({ status: 409, json: { detail: { overbook: true, message, diff: {} } } });
  });
  await page.locator('#fund-tools > summary').click();
  await page.locator('[data-fund-vdel="6"]').click();
  const save = page.locator('#modal [data-save]');
  await save.click();
  await expect(page.locator('#fvd-out')).toContainText(message);
  await expect(save).toBeDisabled();
  await expect(page.locator('[data-fund-ver="6"]')).toBeAttached();
});
