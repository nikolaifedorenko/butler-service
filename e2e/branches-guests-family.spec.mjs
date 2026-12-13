import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './visits.mjs';

const people = ['Алексей', 'Мария', 'Ирина', 'Пётр', 'Дмитрий', 'Анна'].map((name, i) => ({
  name, id: i + 1, can_open_card: true, editable: true,
}));
const partner = { id: 90, kind: 'partner', a: 1, b: 2, former: false, editable: true };
const former = { ...partner, id: 91, a: 3, b: 1, former: true };
const links = [partner, former];
const family = { people, links, kin: [], parents: [] };
const path = '**/api/stays/guests/1/family';
const search = '**/api/stays/guests?details=1*';
const root = async (page, data = family) => {
  await page.route(path + '*', r => r.fulfill({ json: data }));
  await page.evaluate(async () => {
    const { openBoardFamily } = await import('/static/js/modules/stays_family_canvas.js');
    openBoardFamily({ id: 1, name: 'Алексей' });
  });
  await expect(page.locator('[data-family-person="1"]')).toBeVisible();
};
const tree = async (page, data = family, editable = true) => {
  await open(page, 'guests');
  await page.route(path, r => r.fulfill({ json: data }));
  await page.evaluate(async editable => {
    const { renderFamilyTree } = await import('/static/js/modules/stays_family.js');
    const host = document.querySelector('#view-guests .ft') || document.createElement('div');
    host.className = 'ft';
    document.querySelector('#view-guests').prepend(host);
    await renderFamilyTree(host, 1, { editable });
  }, editable);
};
const canvasRefresh = page => page.evaluateHandle(async guest => {
  const { mountFamilyCanvas } = await import('/static/js/modules/stays_family_canvas.js');
  const host = document.querySelector('#view-guests .family-canvas');
  host.classList.remove('hidden');
  return mountFamilyCanvas(host, guest, { isCurrent: () => host.isConnected });
}, people[0]);
const finish = async req => {
  await (await req.response()).finished();
  await new Promise(resolve => setImmediate(resolve));
};
test.beforeEach(async ({ page }) => { await prepare(page); });

test('подписи различают сводных и родных детей, неполные связи и родство через бывшего супруга', async ({ page }) => {
  const labels = await page.evaluate(async people => {
    const { familyLabels } = await import('/static/js/modules/stays_family_layout.js');
    const links = [[4, 1], [4, 2], [5, 2], [5, 3], [4, 8]].map(([a, b]) => ({ a, b, kind: 'parent' }));
    links.push({ kind: 'partner', a: 5, b: 4 }, { kind: 'assistant', a: 1, b: 3 });
    const kin = [{ person_id: 6, title: 'Родственник', via_former: true, degree: 1 }];
    return Object.fromEntries(familyLabels({ people, links, kin }, 1));
  }, people);
  expect(labels).toEqual({ 2: 'Один известный общий родитель', 3: 'Сводный брат или сестра',
    6: 'Родственник (через бывший союз)' });
});

test('ветви из разных поколений не теряют общего ребёнка при обходе промежуточного ряда', async ({ page }) => {
  const diagrams = await page.evaluate(async people => {
    const { familyLayout } = await import('/static/js/modules/stays_family_layout.js');
    const parents = pairs => pairs.map(([a, b]) => ({ kind: 'parent', a, b }));
    const union = (a, b) => ({ kind: 'partner', a, b });
    return [
      [...parents([[1, 3], [2, 5], [4, 5]]), union(1, 2), union(3, 4), union(2, 4)],
      [...parents([[1, 3], [2, 5], [4, 5]]), union(1, 2), union(3, 4)],
      [...parents([[1, 2], [3, 4], [4, 5]]), union(2, 5)],
      [...parents([[1, 2], [1, 3], [2, 4], [3, 4]]), union(1, 6)],
    ].map(links => familyLayout({ people, links }));
  }, people);
  for (const diagram of diagrams) {
    const y = id => diagram.nodes.find(person => person.id === id).y;
    for (const edge of diagram.edges) {
      expect(edge.path).not.toMatch(/NaN|undefined/);
      for (const target of edge.targets || []) {
        for (const link of target.links) expect(y(link.a)).toBeLessThan(y(link.b));
      }
    }
  }
  for (const { edges } of diagrams.slice(0, 2)) {
    const child = edges.flatMap(edge => edge.targets || []).find(t => t.id === 5);
    expect(child.links.map(link => link.a)).toEqual([2, 4]);
  }
  expect(diagrams[2].edges.find(edge => edge.targets?.some(t => t.id === 2)).path).toMatch(/ V \d+ H \d+ V /);
});

test('партнёрство редактируется без полей брака, повторное сохранение без изменений не отправляет запрос', async ({ page }) => {
  const writes = [];
  await root(page);
  const url = '**/api/stays/guest-links/90';
  await page.route(url, r => { writes.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
  for (const change of [false, true]) {
    await click(page, '[data-family-control=union-90]');
    await expect(page.locator('#modal input[type=date]')).toHaveCount(0);
    if (change) await page.locator('#modal [name=former]').check();
    await click(page, '#modal [type=submit]');
    await expect(page.locator('#modal')).toBeHidden();
    expect(writes).toEqual(change ? [{ former: true }] : []);
  }
});

test('неизменённый бывший брак без дат не требует записи', async ({ page }) => {
  await root(page, { ...family, links: [{ ...former, kind: 'spouse' }] });
  await click(page, '[data-family-control=union-91]');
  await expect(page.locator('#modal input[type=date]')).toHaveCount(2);
  await click(page, '#modal [type=submit]');
  await expect(page.locator('#modal')).toBeHidden();
});

test('схема без прав показывает отношения, но не действия над ними', async ({ page }) => {
  const data = { ...family, people: people.map(p => ({ ...p, editable: false, can_open_card: false })),
    links: [{ ...partner, editable: false }, { id: 92, a: 2, b: 3, kind: 'parent', editable: false }] };
  await root(page, data);
  await click(page, '[data-family-person="1"]');
  await expect(page.locator('.family-canvas-edge-label')).toHaveText('Партнёрство');
  await expect(page.locator('[data-family-control]')).toHaveCount(0);
  await expect(page.locator('[data-family-card]')).toHaveCount(0);
});

test('действия в ветви зависят от доступности ребёнка и родителя', async ({ page }) => {
  const data = { ...family, people: people.map(p => ({ ...p, editable: p.id === 1 })),
    links: [{ id: 92, a: 1, b: 2, kind: 'parent' }, { id: 93, a: 3, b: 1, kind: 'parent' }] };
  await root(page, data);
  for (const [control, allowed, hidden] of [['parent-add-1', 'Родитель для Алексей', 'Ещё ребёнок'],
    ['parent-add-2', 'Ещё ребёнок', 'Родитель для Мария'], ['person-1', 'Родитель', 'Брат или сестра']]) {
    await click(page, '[data-family-control=' + control + ']');
    await expect(page.locator('#modal')).toContainText(allowed);
    await expect(page.locator('#modal')).not.toContainText(hidden);
    await page.keyboard.press('Escape');
  }
});

test('пустое дерево без входа из карточки возвращает к шахматке', async ({ page }) => {
  await open(page, 'guestfamily');
  await expect(page.locator('#view-stays.active .sb-grid')).toBeVisible();
});

test('смена центра подавляет поздний отказ чтения семьи и гостя', async ({ page }) => {
  await root(page);
  const gate = Promise.withResolvers();
  const card = '**/api/stays/guests/1/card';
  const focus = path + '?focus_id=2';
  for (const key of [card, focus]) await page.route(key, async r => { await gate.promise; await fail(r, 'Прошлый выбор'); });
  const [profile] = await Promise.all([page.waitForRequest(card), click(page, '[data-family-card="1"]')]);
  const [req] = await Promise.all([page.waitForRequest(focus), page.locator('[data-family-person="2"]').press('Enter')]);
  try { await page.locator('[data-family-person="3"]').press('Enter'); } finally { gate.resolve(); }
  await Promise.all([finish(req), finish(profile)]);
  await expect(page.locator('[data-family-person="3"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#toast-host')).not.toContainText('Прошлый выбор');
});

test('в режиме чтения действующий брак виден со стороны обоих супругов без кнопок изменения', async ({ page }) => {
  const pair = {
    ...family,
    people: people.slice(0, 2).map(person => ({ ...person, editable: false })),
    links: [{ id: 92, kind: 'spouse', a: 1, b: 2, former: false, editable: false }],
  };
  await page.route('**/api/stays/guests/2/family', route => route.fulfill({
    json: { ...pair, kin: [{ person_id: 1, title: 'Супруг' }] },
  }));
  await tree(page, { ...pair, kin: [{ person_id: 2, title: 'Супруга' }] }, false);
  const diagram = page.locator('#view-guests .ft-tree');
  await expect(diagram.locator('.ft-centre')).toHaveText('Алексей');
  await expect(diagram.locator('[data-ft-person="2"] small')).toHaveText('Супруга');
  await expect(diagram.locator('[data-ft-former], [data-ft-del]')).toHaveCount(0);
  await diagram.locator('[data-ft-person="2"]').click();
  await expect(diagram.locator('.ft-centre')).toHaveText('Мария');
  await expect(diagram.locator('[data-ft-person="1"]')).toContainText('Алексей');
  await expect(diagram.locator('[data-ft-person="1"] small')).toHaveText('Супруг');
  await expect(diagram.locator('[data-ft-former], [data-ft-del]')).toHaveCount(0);
});

test('список партнёров доступен для чтения и для восстановления прежней связи', async ({ page }) => {
  await tree(page, family, false);
  await expect(page.locator('.ft-block').first()).toContainText('Мария');
  await expect(page.locator('.ft-actions')).toHaveCount(0);
  await open(page, 'today');
  await tree(page);
  await click(page, '.ft-centre');
  await page.route('**/api/stays/guest-links/91', r => r.fulfill({ json: {} }));
  await click(page, '[data-ft-former-off="91"]');
  await toast(page, 'Связь снова действующая');
});

test('для уже связанного ребёнка сохраняется только второй родитель', async ({ page }) => {
  await tree(page);
  const child = people[4];
  await page.route(search, r => r.fulfill({ json: [child] }));
  await page.route('**/api/stays/guests/5/family', r => r.fulfill({ json: { ...family, parents: [[5, 1]] } }));
  const url = '**/api/stays/guests/2/links';
  await page.route(url, r => r.fulfill({ json: {} }));
  await click(page, '[data-ft-add=child]');
  await page.locator('[data-ft-q]').fill('Дмитрий');
  await click(page, '[data-ft-pick="5"]');
  await expect(page.locator('.ft-child')).toContainText('Связь с первым родителем уже есть');
  await expect(page.locator('[data-ft-create]')).toBeDisabled();
  await expect(page.locator('[data-ft-second-pick="3"]')).toContainText('Бывший партнёр');
  await click(page, '[data-ft-second-pick="2"]');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-ft-create]')]);
  expect(req.postDataJSON()).toMatchObject({ kind: 'parent', guest_id: 5, expected_parent_ids: [1], other_is_parent: false });
  expect(req.postDataJSON()).not.toHaveProperty('also_parent_id');
  await toast(page, 'Связь добавлена');
});

test('два известных родителя блокируют третьего, смена ребёнка не принимает поздний ответ', async ({ page }) => {
  await tree(page);
  const gate = Promise.withResolvers();
  const url = '**/api/stays/guests/5/family';
  await page.route(search, r => r.fulfill({ json: [people[4], people[5]] }));
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: family }); });
  await page.route('**/api/stays/guests/6/family', r => r.fulfill({ json: { ...family, parents: [[6, 1], [6, 4]] } }));
  await click(page, '[data-ft-add=child]');
  const input = page.locator('[data-ft-q]');
  await input.fill('Дм');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-ft-pick="5"]')]);
  try {
    await click(page, '[data-ft-child-change]');
    await input.fill('Ан');
    await click(page, '[data-ft-pick="6"]');
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('.ft-child')).toContainText('уже указаны два родителя');
  await expect(page.locator('[data-ft-create]')).toBeDisabled();
});

test('обязательная фамилия, короткий запрос и пустой поиск родственников', async ({ page }) => {
  await tree(page);
  const reads = [];
  await page.route(search, r => { reads.push(new URL(r.request().url()).searchParams.get('q')); return r.fulfill({ json: [] }); });
  await click(page, '[data-ft-add=partner]');
  await click(page, '[data-ft-create]');
  await toast(page, 'Укажите фамилию');
  const field = page.locator('[data-ft-q]');
  await field.fill('А');
  await field.fill('Аб');
  await expect(page.locator('.ft-add')).toContainText('Гости не найдены');
  expect(reads).toEqual(['Аб']);
  await page.clock.install();
  await field.fill('Петрова');
  await click(page, '[data-ft-cancel]');
  await page.clock.fastForward(500);
  expect(reads).toEqual(['Аб']);
});

test('устаревшие ответы поиска родственника не заменяют текущие результаты', async ({ page }) => {
  await tree(page);
  await click(page, '[data-ft-add=parent]');
  const field = page.locator('[data-ft-q]');
  await page.route(search, r => r.fulfill({ json: [people[3]] }));
  for (const error of [true, false]) {
    const gate = Promise.withResolvers();
    await page.route(search, async r => {
      await gate.promise;
      return error ? fail(r, 'Устаревший ввод') : r.fulfill({ json: [people[1]] });
    }, { times: 1 });
    const [req] = await Promise.all([page.waitForRequest(search), field.fill('Мар')]);
    try {
      await field.fill('Пётр');
      await expect(page.locator('[data-ft-pick="4"]')).toBeVisible();
    } finally { gate.resolve(); }
    await finish(req);
    await expect(page.locator('[data-ft-pick="4"]')).toBeVisible();
    await expect(page.locator('#toast-host')).not.toContainText('Устаревший ввод');
  }
});

test('обновление дерева игнорирует и отказ, и успех более ранней загрузки', async ({ page }) => {
  await tree(page);
  await page.evaluate(async () => {
    const { renderFamilyTree } = await import('/static/js/modules/stays_family.js');
    window.paintTree = id => renderFamilyTree(document.querySelector('#view-guests .ft'), id);
  });
  for (const error of [false, true]) {
    const gate = Promise.withResolvers();
    const url = '**/api/stays/guests/2/family';
    await page.route(url, async r => {
      await gate.promise;
      return error ? fail(r, 'Старый ответ') : r.fulfill({ json: family });
    }, { times: 1 });
    const request = page.waitForRequest(url);
    const oldResult = page.evaluate(() => window.paintTree(2));
    await request;
    try { expect(await page.evaluate(() => window.paintTree(1))).toBe(true); }
    finally { gate.resolve(); }
    expect(await oldResult).toBe(false);
    await expect(page.locator('.ft-centre')).toContainText('Алексей');
  }
});

test('бывшее партнёрство рядом с браком сохраняет обе связи и одну подсказку для второго родителя', async ({ page }) => {
  const data = { ...family, links: [{ ...partner, former: true }, { ...partner, id: 92, kind: 'spouse' }] };
  await root(page, data);
  await expect(page.locator('[data-family-control=union-90]')).toBeVisible();
  await expect(page.locator('[data-family-control=union-92]')).toBeVisible();
  await tree(page, data);
  await click(page, '[data-ft-add=child]');
  await click(page, '[data-ft-child-mode=new]');
  await expect(page.locator('[data-ft-second-pick="2"]')).toHaveCount(1);
  await expect(page.locator('[data-ft-second-pick="2"]')).toContainText('Супруг или супруга');
});

test('при ошибочном выборе ребёнка ранее отмеченный второй родитель не может совпасть с ним', async ({ page }) => {
  await tree(page);
  await page.route(search, r => r.fulfill({ json: [people[1]] }));
  await page.route('**/api/stays/guests/2/family', r => r.fulfill({ json: family }));
  await click(page, '[data-ft-add=child]');
  await click(page, '[data-ft-child-mode=new]');
  await click(page, '[data-ft-second-pick="2"]');
  await expect(page.locator('[data-ft-second-clear]')).toHaveCount(1);
  await click(page, '[data-ft-child-mode=existing]');
  await page.locator('[data-ft-q]').fill('Мария');
  await click(page, '[data-ft-pick="2"]');
  await expect(page.locator('[data-ft-second-clear]')).toHaveCount(0);
  await expect(page.locator('[data-ft-second-pick="3"]')).toBeVisible();
  await expect(page.locator('[data-ft-second-pick="2"]')).toHaveCount(0);
});

test('сохранение правки союза после ухода с дерева не закрывает следующую форму и не перечитывает дерево', async ({ page }) => {
  await root(page);
  const gate = Promise.withResolvers();
  const url = '**/api/stays/guest-links/90';
  await page.route(url, async r => { await gate.promise; await r.fulfill({ json: {} }); });
  await click(page, '[data-family-control=union-90]');
  await page.locator('#modal [name=former]').check();
  let reads = 0;
  await page.route(path + '*', r => { reads++; return r.fulfill({ json: family }); });
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [type=submit]')]);
  try {
    await page.locator('#modal [name=former]').evaluate(field => field.form.requestSubmit());
    await page.keyboard.press('Escape');
    await open(page, 'guests');
    await page.evaluate(async () => (await import('/static/js/modules/stays_forms.js')).openStatusForm({
      id: 739, status: 'confirmed', status_title: 'подтверждена',
    }));
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('#rs-status')).toBeVisible();
  expect(reads).toBe(0);
});

test('устаревшая ошибка чтения семьи не меняет уже закрытый редактор', async ({ page }) => {
  await root(page);
  const gate = Promise.withResolvers();
  await page.route(path, async r => { await gate.promise; await fail(r, 'Прежняя ошибка'); });
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '[data-family-control=union-add-90]')]);
  try {
    await page.keyboard.press('Escape');
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('[data-family-canvas-editor]')).toHaveCount(0);
  await expect(page.locator('[data-family-person="1"]')).toBeVisible();
});

test('удаление связи не перехватывает фокус, если пользователь уже перешёл к масштабу', async ({ page }) => {
  await root(page);
  const gate = Promise.withResolvers();
  await page.route('**/api/stays/guest-links/90', r => r.fulfill({ json: { ok: true } }));
  await page.route(path, async r => {
    await gate.promise;
    await r.fulfill({ json: { ...family, links: [former], people: people.filter(p => p.id !== 2) } });
  });
  await click(page, '[data-family-control=union-remove-90]');
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '#modal button[type=submit]')]);
  const zoom = page.getByRole('button', { name: 'Увеличить масштаб' });
  try { await zoom.focus(); } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('[data-family-person="2"]')).toHaveCount(0);
  await expect(zoom).toBeFocused();
});

test('поздняя ошибка перехода к исходному гостю не вытесняет другой выбор после разрыва связи', async ({ page }) => {
  const gate = Promise.withResolvers();
  await root(page);
  const focus = path + '?focus_id=2';
  await Promise.all([page.waitForResponse(focus), click(page, '[data-family-person="2"]')]);
  await page.route('**/api/stays/guest-links/90', r => r.fulfill({ json: { ok: true } }));
  await page.route(focus, r => fail(r, 'Гость отсоединён', 404));
  await page.route(path, async r => { await gate.promise; await fail(r, 'Повторное чтение устарело'); });
  await page.route(path + '?focus_id=3', r => r.fulfill({ json: { ...family, links: [former], people: people.filter(p => p.id !== 2) } }));
  await click(page, '[data-family-control=union-remove-90]');
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '#modal button[type=submit]')]);
  const active = page.locator('[data-family-person="3"]');
  try {
    await active.press('Enter');
    await expect(page.locator('[data-family-person="2"]')).toHaveCount(0);
  } finally { gate.resolve(); }
  await finish(req);
  await expect(active).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#toast-host')).not.toContainText('Повторное чтение устарело');
});

async function finishChildAfterEscape(page, reply) {
  await root(page);
  const gate = Promise.withResolvers();
  const url = '**/api/stays/guests/1/links';
  await page.route(url, async r => { await gate.promise; await reply(r); });
  await click(page, '[data-family-control=union-add-90]');
  await click(page, '[data-ft-child-mode=new]');
  await page.locator('[data-ft-last]').fill('Серов');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-ft-create]')]);
  try {
    await expect(page.locator('[data-ft-create]')).toBeDisabled();
    await page.keyboard.press('Escape');
    await page.locator('[data-family-control=union-91]').press('Enter');
    await expect(page.locator('#modal [name=former]')).toBeChecked();
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('#modal [name=former]')).toBeChecked();
}

test('добавление ребёнка, завершившееся после Escape, не закрывает новый редактор', async ({ page }) => {
  await finishChildAfterEscape(page, r => r.fulfill({ json: { id: 109 } }));
  await toast(page, 'Связь добавлена');
});

test('ошибка сохранения связи после Escape не появляется поверх нового редактора', async ({ page }) => {
  await finishChildAfterEscape(page, r => fail(r, 'Сбой предыдущей формы'));
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator('#toast-host')).not.toContainText('Сбой предыдущей формы');
});

test('после обновления схемы без редактируемого союза отмена возвращает фокус к гостю', async ({ page }) => {
  await open(page, 'guests');
  await page.route(path, r => r.fulfill({ json: { ...family, people: people.slice(0, 2), links: [partner] } }));
  const refresh = await canvasRefresh(page);
  await click(page, '[data-family-control=union-90]');
  await expect(page.locator('#modal [name=former]')).toBeVisible();
  await page.route(path, r => r.fulfill({ json: { ...family, people: [people[0]], links: [] } }));
  await refresh.evaluate(update => update());
  await refresh.dispose();
  await expect(page.locator('[data-family-control=union-90]')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.locator('[data-family-person="1"]')).toBeFocused();
});

test('сохранение профиля после перехода из дерева не запускает обновление старой схемы', async ({ page }) => {
  const person = { ...people[0], last_name: people[0].name, revision: 1, preferences: {}, fields: {}, special_dates: [], links: [], stays: [] };
  const url = '**/api/stays/guests/1';
  await page.route(url, r => r.fulfill({ json: person }));
  await page.route(url + '/card', r => r.fulfill({ json: person }));
  await page.route(url + '/prefs', r => r.fulfill({ json: [] }));
  await root(page);
  await click(page, '[data-family-card="1"]');
  await click(page, '#gc-edit');
  await page.locator('#gf-note').fill('Подушка');
  let reads = 0;
  await page.route(path + '*', r => { reads++; return r.fulfill({ json: family }); });
  await open(page, 'guests');
  await click(page, '#modal [data-save]');
  await toast(page, 'Гость сохранён');
  await expect(page.locator('#view-guests')).toBeVisible();
  expect(reads).toBe(0);
});

test('после смены раздела сохранение новой брони не обновляет скрытую шахматку', async ({ page }) => {
  await open(page);
  await expect(page.locator('#stays-body .sb-grid')).toBeVisible();
  await click(page, '#sb-new');
  await page.locator('#rf-number').fill('R669');
  await page.route(search, r => r.fulfill({ json: [{ ...people[0], short: people[0].name, vip_code_id: null }] }));
  await page.locator('#rf-guest-q').fill('Алексей');
  await click(page, '[data-pick-guest]');
  let reads = 0;
  await page.route('**/api/stays/board/units?*', r => { reads++; return r.continue(); });
  const url = '**/api/stays/reservations';
  await page.route(url, r => r.fulfill({ json: { result: { id: 669 }, diff: {} } }));
  await open(page, 'guests');
  const [req] = await Promise.all([page.waitForRequest(url), click(page, '#modal [data-save]')]);
  await finish(req);
  await toast(page, 'Бронь сохранена');
  await expect(page.locator('#gl-q')).toBeVisible();
  expect(reads).toBe(0);
});

test('неполное дерево различает участника связи, имя центра и родителя по номерам', async ({ page }) => {
  await tree(page, { ...family, people: [people[4]], kin: [{ person_id: 3, title: 'Бывший партнёр' }] });
  await expect(page.locator('.ft-person[data-ft-person="2"]')).toContainText('#2');
  await expect(page.locator('.ft-kin-name')).toHaveText('#3');
  await page.route(search, r => r.fulfill({ json: [people[4]] }));
  await page.route('**/api/stays/guests/5/family', r => r.fulfill({ json: {
    ...family, people: [people[4]], parents: [[5, 7]],
  } }));
  await click(page, '[data-ft-add=child]');
  await expect(page.locator('.ft-parents')).toContainText('#1');
  await page.locator('[data-ft-q]').fill('Дм');
  await click(page, '[data-ft-pick="5"]');
  await expect(page.locator('.ft-child li')).toContainText('#7');
});

test('при отсутствии исходного гостя в ответе схема доступна с заголовком по номеру', async ({ page }) => {
  await open(page, 'guests');
  await page.route(path, r => r.fulfill({ json: { ...family, people: [{ ...people[1], name: 'Мария ' }], links: [] } }));
  await page.evaluate(async guest => {
    const { mountFamilyCanvas } = await import('/static/js/modules/stays_family_canvas.js');
    const host = document.querySelector('#view-guests .family-canvas');
    host.classList.remove('hidden');
    mountFamilyCanvas(host, guest, { isCurrent: () => host.isConnected });
  }, people[0]);
  await expect(page.locator('.family-canvas-heading .sub')).toContainText('гостя · 1');
  await expect(page.locator('.family-canvas-initials')).toHaveText('М');
});

test('у гостя без родителей меню не предлагает брата или сестру', async ({ page }) => {
  await root(page);
  await click(page, '[data-family-control=person-1]');
  await expect(page.locator('#modal')).toContainText('Родитель');
  await expect(page.locator('#modal')).not.toContainText('Брат или сестра');
});

test('неверный ответ редактора после отмены не затрагивает открытый вместо него союз', async ({ page }) => {
  await root(page);
  const gate = Promise.withResolvers();
  await page.route(path, async r => { await gate.promise; await r.fulfill({ json: {} }); });
  const [req] = await Promise.all([page.waitForRequest(path), click(page, '[data-family-control=union-add-90]')]);
  try {
    await page.keyboard.press('Escape');
    await click(page, '[data-family-control=union-90]');
  } finally { gate.resolve(); }
  await finish(req);
  await expect(page.locator('#modal [name=former]')).toBeVisible();
  await expect(page.locator('#modal [role=alert]')).toBeEmpty();
});

test('параллельное обновление прав исключает добавление ребёнка через старое меню', async ({ page }) => {
  await open(page, 'guests');
  const data = { ...family, links: [{ id: 92, a: 2, b: 1, kind: 'parent' }] };
  await page.route(path, r => r.fulfill({ json: data }));
  const refresh = await canvasRefresh(page);
  await click(page, '[data-family-control=person-1]');
  await page.route(path, r => r.fulfill({ json: { ...data, people: people.map(p => ({ ...p, editable: false })) } }));
  await refresh.evaluate(update => update());
  await refresh.dispose();
  await page.getByRole('button', { name: 'Брат или сестра' }).click();
  await expect(page.locator('#modal')).toBeHidden();
  await expect(page.locator('[data-family-control=person-1]')).toHaveCount(0);
});

test('закрытие карточки после обновления дерева возвращает фокус на узел либо заголовок', async ({ page }) => {
  const card = { ...people[0], last_name: people[0].name, revision: 1, preferences: {}, fields: {}, special_dates: [], links: [], stays: [] };
  const url = '**/api/stays/guests/1';
  await page.route(url + '/card', r => r.fulfill({ json: card }));
  await page.route(url + '/prefs', r => r.fulfill({ json: [] }));
  for (const personKept of [true, false]) {
    await root(page);
    await click(page, '[data-family-card="1"]');
    await expect(page.locator('#drawer')).toBeVisible();
    await page.route(path, r => r.fulfill({ json: {
      ...family, people: [{ ...people[personKept ? 0 : 1], can_open_card: false }], links: [],
    } }), { times: 1 });
    await page.evaluate(async guest => {
      const { mountGuestFamily } = await import('/static/js/modules/stays_family_canvas.js');
      const host = document.querySelector('#view-guestfamily .family-canvas');
      mountGuestFamily(host, guest, { isCurrent: () => host.isConnected });
    }, people[0]);
    await expect(page.locator('.family-canvas-hint')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator(personKept ? '[data-family-person="1"]' : '#view-guestfamily h2')).toBeFocused();
    await open(page, 'guests');
  }
});

test('после исчезновения выбранного гостя и союза фокус переходит к заголовку', async ({ page }) => {
  await open(page, 'guests');
  await page.route(path, r => r.fulfill({ json: family }));
  const refresh = await canvasRefresh(page);
  await click(page, '[data-family-control=union-90]');
  await page.route(path, r => r.fulfill({ json: { ...family, people: [people[1]], links: [] } }));
  await refresh.evaluate(update => update());
  await refresh.dispose();
  await page.keyboard.press('Escape');
  await expect(page.locator('.family-canvas h2')).toBeFocused();
  await page.getByRole('button', { name: 'К исходному гостю' }).click();
  await expect(page.locator('[data-family-person="2"]')).toBeVisible();
});
