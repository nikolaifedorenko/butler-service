import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

const snapshot = {
  version: { status: 'draft', rev: 7, id: 12, valid_from: '2094-01-01' },
  groups: [{ id: 1, title: 'Море', path: [1] }],
  categories: [{ id: 4, title: 'Семейный' }],
  flags: [{ id: 1, title: 'Балкон' }, { id: 2, title: 'Лес', group_id: 3 },
    { id: 3, title: 'Парк', group_id: 3 }, { id: 4, title: 'Сейф', group_id: 5 }, { id: 5, archived: true }],
  flag_groups: [{ id: 3, title: 'Вид', multiple: false }, { id: 5, title: 'В номере', multiple: true }],
  units: [1, 2, 3].map(id => ({ id, label: String(200 + id), category_id: 4, group_id: 1, floor: '2',
    flags: [1], linked_unit_id: id === 3 ? null : 3 - id, area: 27.5, bedrooms: 1, capacity: 3 })),
};

async function setup(page, mode, snap = snapshot) {
  await login(page, 'admin');
  const writes = [];
  await page.route('**/api/stays/fund/draft/*', route => {
    writes.push(route.request().postDataJSON());
    return route.fulfill({ json: { rev: 8, ids: [41] } });
  });
  await page.evaluate(async ([s, m]) => {
    const { openFundSeries } = await import('/static/js/modules/stays_fund_series.js');
    openFundSeries(s, () => {}, m);
  }, [snap, mode]);
  return writes;
}

const field = (page, name) => page.locator('#modal [name=' + name + ']');
const chip = (page, label) => page.locator('#modal [data-series-item]').getByText(label, { exact: true });
const set = (page, name, value) => field(page, name).fill(String(value));
const save = page => page.locator('#series-save').click();

test('Серия с шагом, исключениями и ручным возвратом номеров', async ({ page }) => {
  const writes = await setup(page, 'create');
  await page.locator('#modal form').evaluate(form => form.requestSubmit());
  expect(writes).toHaveLength(0);
  await set(page, 'start', 101);
  await set(page, 'end', 150);
  await field(page, 'rule').selectOption('step');
  await set(page, 'step', 2);
  await set(page, 'skip', '113,121,135-141');
  await expect(page.locator('#series-summary')).toContainText('19 из 25');
  await chip(page, '113').click();
  await chip(page, '101').click();
  await chip(page, '105').click({ modifiers: ['Shift'] });
  await field(page, 'node').selectOption('1');
  await set(page, 'floor', 1);
  await page.getByLabel('Балкон').check();
  await page.getByLabel('Парк', { exact: true }).check();
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes[0].units).toHaveLength(17);
  expect(writes[0].units[0]).toMatchObject({ label: '107', group_id: 1, floor: '1', flags: [3, 1] });
  expect(writes[0].units.map(r => r.label)).toContain('113');
});

const titles = page => page.locator('#modal [data-series-item][aria-pressed=true] span').allTextContents();
const disabled = page => expect(page.locator('#series-save')).toBeDisabled();
const layout = (page, value) => field(page, 'layout').selectOption(value);
const rule = (page, value) => field(page, 'rule').selectOption(value);

test('Несколько этажей, окончания, диапазоны и неверный ввод', async ({ page }) => {
  const writes = await setup(page, 'create');
  await set(page, 'end', 3001);
  await disabled(page);
  await set(page, 'end', 0);
  await disabled(page);
  await set(page, 'end', '');
  await disabled(page);
  await set(page, 'end', 3);
  await rule(page, 'even');
  expect(await titles(page)).toEqual(['02']);
  await rule(page, 'odd');
  expect(await titles(page)).toEqual(['01', '03']);
  await rule(page, 'all');
  await layout(page, 'floors');
  await set(page, 'low', 4);
  await disabled(page);
  await set(page, 'low', 1);
  await disabled(page); // 201–203 уже существуют
  await set(page, 'prefix', 'А-');
  await set(page, 'ends', 'п');
  await disabled(page);
  await set(page, 'ends', '02');
  await set(page, 'skip', '303-301');
  await disabled(page);
  await set(page, 'skip', 'А-101, 103, 301–303');
  expect(await titles(page)).toEqual(['А-201', 'А-203']);
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes[0].units[0]).toMatchObject({ floor: '2', flags: [], group_id: null });
});

test('Список вручную, повторы и ограничение длины', async ({ page }) => {
  const writes = await setup(page, 'create');
  await layout(page, 'list');
  await disabled(page);
  await set(page, 'names', 'a,'.repeat(3001));
  await disabled(page);
  await set(page, 'names', 'A'.repeat(41));
  await disabled(page);
  await set(page, 'names', 'Вилла А, вилла а');
  await disabled(page);
  await set(page, 'names', 'Вилла 1; Вилла 2\nВилла 3');
  await page.getByLabel('Сейф').check();
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes[0].units.map(u => u.label)).toEqual(['Вилла 1', 'Вилла 2', 'Вилла 3']);
});

test('Назначить особенности уже созданным номерам и повторить после ошибки', async ({ page }) => {
  const writes = await setup(page, 'assign');
  await layout(page, 'list');
  await set(page, 'names', '201, 202, 204');
  await page.getByLabel('Лес').check();
  await disabled(page);
  await set(page, 'names', '201, 203');
  await set(page, 'floor', 5);
  await disabled(page);
  await set(page, 'floor', 2);
  await field(page, 'node').selectOption('1');
  await page.route('**/draft/assign-features', route => route.fulfill({ status: 409, json: { detail: 'Не сохранено' } }), { times: 1 });
  await save(page);
  await expect(page.locator('#series-preview [role=status]')).toContainText('Не сохранено');
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes).toEqual([{ draft_id: 12, rev: 7, flags: [2], unit_ids: [1, 3], remove: false }]);
});

test('Копирование этажей с дверью и площадью', async ({ page }) => {
  const writes = await setup(page, 'copy');
  await field(page, 'node').selectOption('1');
  await set(page, 'source', 2);
  await set(page, 'targets', '3, 4');
  await chip(page, '301').click();
  await disabled(page);
  await chip(page, '301').click();
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes[0].units).toHaveLength(6);
  expect(writes[0].units[0]).toMatchObject({ label: '301', area: 27.5, linked_label: '302' });
  expect(writes[0].units[4].linked_label).toBe('401');
});

test('Пустой справочник, отмена и закрытие до ответа', async ({ page }) => {
  await setup(page, 'create', { ...snapshot, categories: [], flags: [] });
  await disabled(page);
  await page.getByRole('button', { name: 'Отмена' }).click();
  await page.evaluate(async snap => {
    const { openFundSeries } = await import('/static/js/modules/stays_fund_series.js');
    openFundSeries(snap, () => {}, 'create');
  }, snapshot);
  await page.route('**/draft/series', async route => {
    await page.keyboard.press('Escape');
    await route.fulfill({ json: { ids: [], rev: 8 } });
  });
  const saved = page.waitForResponse('**/draft/series');
  await save(page);
  await saved;
  await expect(page.locator('#series-save')).toHaveCount(0);
});

test('Копирование отклоняет слишком много этажей и неподходящую нумерацию', async ({ page }) => {
  const units = Array(50).fill({ ...snapshot.units[0], label: 'А' });
  await setup(page, 'copy', { ...snapshot, units });
  await field(page, 'node').selectOption('1');
  await set(page, 'source', 2);
  await set(page, 'targets', '4,'.repeat(65));
  await expect(page.locator('#series-preview')).toContainText('3 000');
  await set(page, 'targets', '3А');
  await expect(page.locator('#series-preview')).toContainText('указан неверно');
});

test('Точное обозначение и узел защищают соседний номер при массовом назначении', async ({ page }) => {
  const units = [{ ...snapshot.units[0], label: 'A1' }, { ...snapshot.units[1], label: 'a1' }];
  const writes = await setup(page, 'assign', { ...snapshot, units });
  await layout(page, 'list');
  await set(page, 'names', 'A1');
  await page.getByLabel('Парк', { exact: true }).check();
  await field(page, 'node').selectOption('');
  await disabled(page);
  await field(page, 'node').selectOption('*');
  await save(page);
  await expect(page.locator('#series-save')).toHaveCount(0);
  expect(writes[0].unit_ids).toEqual([1]);
});

test('Префикс, сохранение окончаний и новая нумерация при копировании', async ({ page }) => {
  const units = snapshot.units.map((u, i) => ({ ...u, label: i === 2 ? 'Вилла' : 'А-' + (205 + i) }));
  await setup(page, 'copy', { ...snapshot, units });
  await field(page, 'node').selectOption('1');
  await set(page, 'source', 2);
  await set(page, 'targets', '2');
  await expect(page.locator('#series-preview')).toContainText('Этаж занят');
  await set(page, 'targets', '3');
  await set(page, 'prefix', 'А-');
  expect(await titles(page)).toEqual(['А-305', 'А-306', 'А-303']);
  await field(page, 'format').selectOption('order');
  expect(await titles(page)).toEqual(['А-301', 'А-302', 'А-303']);
});

test('После конфликта ревизии повторная запись серии заблокирована', async ({ page }) => {
  const writes = await setup(page, 'create');
  await page.route('**/draft/series', route => route.fulfill({
    status: 409, json: { detail: { code: 'stale_fund_draft', message: 'Изменена версия' } },
  }));
  await save(page);
  await expect(page.locator('#series-preview')).toContainText('Изменена версия');
  await disabled(page);
  expect(writes).toEqual([]);
});

async function mountInline(page, snap = snapshot, node = null) {
  await page.evaluate(async ([s, selected]) => {
    const { fundSeriesView, mountFundSeries } = await import('/static/js/modules/stays_fund_series.js');
    const { render } = await import('/static/js/ui/html.js');
    const host = document.createElement('div');
    host.className = 'fund-v2';
    document.body.prepend(host);
    render(fundSeriesView(s, tab => { host.dataset.go = tab; }), host);
    mountFundSeries(host, s, () => host.remove(), selected ?? undefined);
  }, [snap, node]);
}

test('Встроенное добавление с предпросмотром и исправлением исключений', async ({ page }) => {
  await login(page, 'admin');
  await mountInline(page);
  const form = page.locator('[data-fund-series-form]');
  const preview = form.locator('#series-preview');
  await expect(preview).toBeVisible();
  await expect(preview).toContainText('Выбрано 30 из 30');
  const change = name => form.locator('[name=' + name + ']');
  await change('rule').selectOption('step');
  await change('skip').fill('103, 107–111, 151');
  await change('ends').fill('13');
  await expect(preview).toContainText('Вне последовательности: 151');
  await expect(preview).toContainText('Выбрано 10 из 15');
  await preview.getByText('103', { exact: true }).click();
  await preview.getByText('109', { exact: true }).click({ modifiers: ['Shift'] });
  await expect(preview).toContainText('Выбрано 13 из 15');
  await preview.getByText('Снять ручные правки').click();
  await expect(preview).toContainText('Выбрано 10 из 15');
  await change('rule').selectOption('odd');
  await form.locator('[data-series-mode=floors]').click();
  await expect(preview).toContainText('Этаж 3');
  await disabled(page);
  await change('rule').selectOption('even');
  await expect(preview).toContainText('202');
  await form.locator('[data-series-mode=list]').click();
  await change('names').fill('Вилла А, вилла а');
  await disabled(page);
  await change('names').fill('Вилла А, Вилла Б');
  await form.getByLabel('Лес').check();
  await form.getByLabel('Парк').check();
  const request = page.waitForRequest('**/draft/series');
  await page.route('**/draft/series', route => route.fulfill({ json: { ids: [4, 5], rev: 8 } }));
  await save(page);
  expect((await request).postDataJSON().units).toEqual(['Вилла А', 'Вилла Б'].map(label =>
    ({ label, floor: '1', category_id: 4, group_id: null, flags: [3] })));
  await expect(form).toHaveCount(0);
});

test('Выбранные номера сохраняют категорию и особенности одной командой', async ({ page }) => {
  await login(page, 'admin');
  const writes = [];
  await page.route('**/draft/assign-features', route => {
    writes.push(route.request().postDataJSON());
    return route.fulfill({ json: { rev: 8 } });
  });
  for (const action of ['keep', 'replace', 'add', 'remove']) {
    await page.evaluate(async s => {
      const { openSelectedUnits } = await import('/static/js/modules/stays_fund_series.js');
      openSelectedUnits(s, [1, 3], () => {});
    }, snapshot);
    const modal = page.locator('#modal');
    const submit = modal.getByRole('button', { name: 'Сохранить' });
    await expect(submit).toBeDisabled();
    if (action !== 'remove') await field(page, 'category').selectOption('4');
    if (action !== 'keep') await field(page, 'action').selectOption(action);
    if (['add', 'remove'].includes(action)) await modal.getByLabel('Балкон').check();
    await submit.click();
    await expect(submit).toHaveCount(0);
    expect(writes.at(-1)).toEqual({ draft_id: 12, rev: 7, unit_ids: [1, 3], action,
      ...(action === 'remove' ? {} : { category_id: 4 }),
      ...(action === 'keep' ? {} : { flags: action === 'replace' ? [] : [1] }) });
  }
});

test('Добавление из раздела и переходы в справочник и фонд', async ({ page }) => {
  await login(page, 'admin');
  await mountInline(page, { ...snapshot, categories: [] });
  const empty = page.locator('.fund-v2').filter({ hasText: 'Нужна категория' });
  await empty.getByText('Типы и категории →').click();
  await expect(empty).toHaveAttribute('data-go', 'directories');
  await empty.evaluate(node => node.remove());
  await mountInline(page, { ...snapshot, categories: [{ id: 4, code: 'STD', title: 'Стандарт' }],
    flag_groups: [{ id: 3, title: 'Вид', required: true, multiple: false, color: '#227755' },
      { id: 10, title: 'Пустая', multiple: true }] }, 1);
  const form = page.locator('[data-fund-series-form]');
  await expect(form.locator('[name=node]')).toHaveValue('1');
  await expect(form.locator('[name=category]')).toContainText('STD · Стандарт');
  await expect(form.locator('.pick')).toContainText('Вид *');
  await form.getByLabel('Лес').check();
  await form.getByLabel('Лес').uncheck();
  await form.getByText('Открыть фонд · 3').click();
  await expect(page.locator('[data-go=units]')).toHaveCount(1);
});

test('Ошибка массового изменения разрешает повтор, конфликт ревизии блокирует его', async ({ page }) => {
  await login(page, 'admin');
  let attempts = 0;
  await page.route('**/draft/assign-features', route => route.fulfill({ status: 409, json: { detail: ++attempts === 1
    ? 'Проверьте выбор' : { code: 'stale_fund_draft', message: 'Изменена версия' } } }));
  await page.evaluate(async s => {
    const { openSelectedUnits } = await import('/static/js/modules/stays_fund_series.js');
    openSelectedUnits(s, new Set([2]), () => { document.body.dataset.refreshed = 'yes'; },
      () => { document.body.dataset.saved = 'yes'; });
  }, snapshot);
  const submit = page.locator('#modal [data-assignment-save]');
  await field(page, 'action').selectOption('replace');
  await submit.click();
  await expect(page.locator('.fund-assignment')).toContainText('Проверьте выбор');
  await submit.click();
  await expect(page.locator('.fund-assignment')).toContainText('Изменена версия');
  await expect(page.locator('body')).toHaveAttribute('data-refreshed', 'yes');
  await expect(page.locator('body')).not.toHaveAttribute('data-saved');
  await expect(submit).toBeDisabled();
});

test('Ответ на массовое изменение не закрывает следующее окно', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async s => {
    const { openSelectedUnits } = await import('/static/js/modules/stays_fund_series.js');
    openSelectedUnits(s, [1], () => { document.body.dataset.assignment = 'saved'; });
  }, snapshot);
  await page.route('**/draft/assign-features', async route => {
    await page.keyboard.press('Escape');
    await page.evaluate(async s => {
      const { openSelectedUnits } = await import('/static/js/modules/stays_fund_series.js');
      openSelectedUnits(s, [2, 3], () => {});
    }, snapshot);
    await route.fulfill({ json: { rev: 8 } });
  });
  await field(page, 'category').selectOption('4');
  await page.locator('[data-assignment-save]').click();
  await expect(page.locator('body')).toHaveAttribute('data-assignment', 'saved');
  await expect(page.locator('#modal-title')).toContainText('Выбрано номеров · 2');
});

test('Конфликт встроенной серии сохраняет ввод до явного перехода к актуальному списку', async ({ page }) => {
  await login(page, 'admin');
  await mountInline(page);
  const form = page.locator('[data-fund-series-form]');
  await form.locator('[name=prefix]').fill('В-');
  await form.locator('[name=skip]').fill('103');
  await form.getByLabel('Парк').check();
  await form.getByText('В-105', { exact: true }).click();
  const attempts = [];
  await page.route('**/draft/series', route => {
    attempts.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: { detail: { code: 'stale_fund_draft', message: 'Изменена версия' } } });
  });
  await save(page);
  await expect(form.getByRole('status')).toContainText('Изменена версия');
  await expect(form.locator('[name=prefix]')).toHaveValue('В-');
  await expect(form.locator('[name=prefix]')).not.toBeEditable();
  await expect(form.locator('[name=skip]')).toHaveValue('103');
  await expect(form.getByLabel('Парк')).toBeChecked();
  await expect(form.locator('#series-summary')).toContainText('Выбрано 28 из 30');
  await expect(form.getByText('В-105', { exact: true })).toBeDisabled();
  await disabled(page);
  await form.getByRole('button', { name: 'Открыть актуальный список' }).click();
  await expect(page.locator('[data-go=units]')).toHaveCount(1);
  expect(attempts).toHaveLength(1);
});

test('Только успешное изменение выбранных номеров вызывает обработчик сохранения', async ({ page }) => {
  await login(page, 'admin');
  await page.route('**/draft/assign-features', route => route.fulfill({ json: { rev: 8 } }));
  await page.evaluate(async s => {
    const { openSelectedUnits } = await import('/static/js/modules/stays_fund_series.js');
    openSelectedUnits(s, [1], () => { document.body.dataset.refreshed = 'yes'; },
      () => { document.body.dataset.saved = 'yes'; });
  }, snapshot);
  await field(page, 'category').selectOption('4');
  await page.locator('[data-assignment-save]').click();
  await expect(page.locator('body')).toHaveAttribute('data-saved', 'yes');
  await expect(page.locator('body')).not.toHaveAttribute('data-refreshed');
});
