import AxeBuilder from '@axe-core/playwright';
import { expect, test } from './fixtures.mjs';
import { click, fail, open, prepare, toast } from './visits.mjs';

const people = ['Алексей', 'Вера', 'Ирина', 'Николай'].map((name, i) => ({ id: i + 1, name, editable: true, can_open_card: true }));
const root = '**/api/stays/guests/1/family';
const links = [
  { id: 51, a: 4, b: 1, kind: 'parent', editable: true },
  { id: 52, a: 1, b: 2, kind: 'spouse', editable: true },
  { id: 53, a: 1, b: 3, kind: 'spouse', former: true, editable: true },
];
const family = { people, links, parents: [[1, 4]], kin: [{ person_id: 2, title: 'Супруга', degree: 1 }] };
const focus = (page, id) => click(page, '[data-family-person="' + id + '"]');
const canvas = page => page.evaluate(async () => {
  const { openBoardFamily } = await import('/static/js/modules/stays_family_canvas.js');
  openBoardFamily({ id: 1, name: 'Алексей' });
});
async function tree(page) {
  await page.evaluate(async () => {
    const { renderFamilyTree } = await import('/static/js/modules/stays_family.js');
    const host = document.createElement('div');
    host.className = 'ft';
    document.querySelector('#view-guests').prepend(host);
    await renderFamilyTree(host, 1, { editable: true });
  });
}

test.beforeEach(async ({ page }) => {
  await prepare(page);
  await page.route(root + '*', r => r.fulfill({ json: family }));
  await open(page, 'guests');
  await expect(page.locator('#gl-total')).toBeVisible();
});

test('ошибки загрузки и смены центра сохраняют доступное дерево', async ({ page }) => {
  await page.route(root, r => fail(r, 'Ошибка дерева'), { times: 1 });
  await canvas(page);
  await expect(page.locator('#view-guestfamily [role=alert]')).toContainText('Ошибка дерева');
  await click(page, '#view-guestfamily [role=alert] button');
  await page.route(root + '?focus_id=2', r => fail(r, 'Ошибка выбора'), { times: 1 });
  await focus(page, 2);
  await toast(page, 'Ошибка выбора');
  const active = page.locator('[data-family-person="1"]');
  await expect(active).toHaveAttribute('aria-pressed', 'true');
  await focus(page, 2);
  await page.getByRole('button', { name: 'К исходному гостю' }).click();
  await expect(active).toHaveAttribute('aria-pressed', 'true');
  const zoom = page.locator('.family-canvas-zoom output');
  const before = await zoom.innerText();
  await page.getByRole('button', { name: 'Уменьшить масштаб' }).click();
  await expect(zoom).not.toHaveText(before);
  await page.route('**/api/stays/guests/1/card', r => fail(r, 'Ошибка профиля'));
  await click(page, '[data-family-card="1"]');
  await toast(page, 'Ошибка профиля');
  await page.getByRole('button', { name: 'К шахматке' }).click();
  await expect(page.locator('#view-stays.active')).toBeVisible();
});

test('после удаления связи с выбранным гостем дерево возвращается к исходному', async ({ page }) => {
  let removed = false;
  await page.route(root + '*', r => {
    if (removed && r.request().url().includes('focus_id=2')) return fail(r, 'Связь удалена', 404);
    return r.fulfill({ json: removed ? { ...family, people: people.filter(p => p.id !== 2),
      links: links.filter(l => l.id !== 52), kin: [] } : family });
  });
  const url = '**/api/stays/guest-links/52';
  await page.route(url, r => { removed = true; return r.fulfill({ json: { ok: true } }); });
  await page.route(url, r => fail(r, 'Связь изменилась'), { times: 1 });
  await canvas(page);
  await Promise.all([page.waitForResponse(root + '?focus_id=2'), focus(page, 2)]);
  await click(page, '[data-family-control=union-remove-52]');
  await click(page, '#modal button[type=submit]');
  await expect(page.locator('[data-family-error]')).toContainText('Связь изменилась');
  await click(page, '#modal button[type=submit]');
  await expect(page.locator('[data-family-person="2"]')).toHaveCount(0);
  await expect(page.locator('[data-family-person="1"]')).toHaveAttribute('aria-pressed', 'true');
});

test('бывший брак проверяет даты до отправки запроса', async ({ page }) => {
  await canvas(page);
  await click(page, '[data-family-control=person-1]');
  await expect(page.locator('#modal')).toContainText('Брат или сестра');
  await page.getByRole('button', { name: 'Бывший супруг или супруга', exact: true }).click();
  const dates = page.locator('#modal input[type=date]');
  await dates.last().fill('2010-02-01');
  await dates.first().fill('2012-01-01');
  await page.locator('[data-ft-last]').fill('Серова');
  const url = '**/api/stays/guests/1/links';
  const sent = [];
  await page.route(url, r => { sent.push(r.request().postDataJSON()); return fail(r, 'Отказ связи'); });
  await click(page, '[data-ft-create]');
  await toast(page, 'Дата окончания брака раньше даты начала');
  expect(sent).toHaveLength(0);
  await dates.last().fill('2014-03-02');
  await click(page, '[data-ft-create]');
  await toast(page, 'Отказ связи');
  expect(sent[0]).toMatchObject({ kind: 'spouse', former: true, marriage_start: '2012-01-01', marriage_end: '2014-03-02' });
  await click(page, '[data-ft-cancel]');
  await expect(page.locator('[data-family-canvas-editor]')).toHaveCount(0);
});

test('переход по родству, восстановление брака и удаление связи обрабатывают отказ', async ({ page }) => {
  await tree(page);
  await page.route('**/api/stays/guests/2/family', r => fail(r, 'Ошибка перехода'));
  await click(page, '.ft-kin button');
  await toast(page, 'Ошибка перехода');
  const url = '**/api/stays/guest-links/53';
  await page.route(url, r => fail(r, r.request().method() === 'DELETE' ? 'Ошибка удаления' : 'Ошибка возврата'));
  await click(page, '[data-ft-former-off="53"]');
  await toast(page, 'Ошибка возврата');
  await click(page, '[data-ft-del="53"]');
  await toast(page, 'Ошибка удаления');
  await expect(page.locator('[data-ft-del="53"]')).toBeEnabled();
});

test('новый брак передаёт решение о прежнем браке, поиск можно повторить', async ({ page }) => {
  await tree(page);
  await click(page, '[data-ft-add=spouse]');
  await page.route('**/api/stays/guests?details=1*', r => fail(r, 'Ошибка поиска'));
  await page.locator('[data-ft-q]').fill('Петров');
  await toast(page, 'Ошибка поиска');
  await page.locator('[data-ft-last]').fill('Петрова');
  const url = '**/api/stays/guests/1/links';
  await page.route(url, r => fail(r, 'Ошибка записи'));
  for (const choice of [false, true]) {
    await page.locator('[data-ft-make-former]').setChecked(choice);
    const [req] = await Promise.all([page.waitForRequest(url), click(page, '[data-ft-create]')]);
    expect(req.postDataJSON().also_former_id).toBe(choice ? 52 : undefined);
  }
  await click(page, '[data-ft-cancel]');
  await expect(page.locator('[data-ft-q]')).toHaveCount(0);
});

test('редактор ребёнка показывает доступного второго родителя и отказ чтения семьи', async ({ page }) => {
  await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'stays.edit'); });
  await page.route(root, r => r.fulfill({ json: { ...family,
    people: people.map(p => ({ ...p, editable: p.id !== 3 })) } }));
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [{ id: 5, name: 'Максим' }] }));
  await page.route('**/api/stays/guests/5/family', r => fail(r, 'Ошибка родителей'));
  await tree(page);
  await click(page, '[data-ft-add=child]');
  await click(page, '[data-ft-child-mode=new]');
  await expect(page.locator('[data-ft-second-pick="2"]')).toBeVisible();
  await expect(page.locator('[data-ft-second-pick="3"]')).toHaveCount(0);
  await click(page, '[data-ft-child-mode=existing]');
  await page.locator('[data-ft-q]').fill('Максим');
  await click(page, '[data-ft-pick="5"]');
  await expect(page.locator('.ft-add')).toContainText('Ошибка родителей');
  await expect(page.locator('[data-ft-create]')).toBeDisabled();
});

test('ошибка загрузки простого дерева отображается в его области', async ({ page }) => {
  await page.route(root, r => fail(r, 'Семья недоступна'));
  await tree(page);
  await expect(page.locator('#view-guests .ft')).toContainText('Семья недоступна');
});

test('связь между разными рядами не проходит через карточки', async ({ page }) => {
  // Два поколения, бывшие партнёры которых теперь составляют пару.
  const result = await page.evaluate(async people => {
    const { familyLayout } = await import('/static/js/modules/stays_family_layout.js');
    const diagram = familyLayout({ people, links: [
      { id: 1, a: 1, b: 2, kind: 'parent' },
      { id: 2, a: 3, b: 4, kind: 'partner' },
      { id: 3, a: 1, b: 3, kind: 'partner', former: true },
      { id: 4, a: 2, b: 4, kind: 'partner', former: true },
    ] });
    const last = diagram.edges.find(e => e.link?.id === 4);
    return { path: last.path, right: Math.max(...diagram.nodes.map(n => n.x)), width: diagram.width };
  }, people);
  const turns = Array.from(result.path.matchAll(/H ([0-9.]+)/g), m => Number(m[1]));
  expect(Math.max(...turns)).toBeGreaterThan(result.right);
  expect(Math.max(...turns)).toBeLessThan(result.width);
});

test('редактор связи сообщает о неполном ответе вместо бесконечной загрузки', async ({ page }) => {
  await canvas(page);
  await click(page, '[data-family-control=person-1]');
  await page.route(root, r => r.fulfill({ json: { links: [] } }), { times: 1 });
  await page.getByRole('button', { name: 'Бывший супруг или супруга', exact: true }).click();
  await expect(page.locator('[data-family-canvas-editor]')).toContainText('Некорректные данные семейного дерева');
});

test('конфликт при добавлении ребёнка обновляет показанных родителей', async ({ page }) => {
  const child = { id: 5, name: 'Максим' };
  await page.route('**/api/stays/guests?details=1*', r => r.fulfill({ json: [child] }));
  let parents = [];
  await page.route('**/api/stays/guests/5/family', r => r.fulfill({ json: { ...family, people: [...people, child], parents } }));
  await page.route('**/api/stays/guests/1/links', r => {
    parents = [[5, 4]];
    return fail(r, 'Родительские связи изменились', 409);
  });
  await tree(page);
  await click(page, '[data-ft-add=child]');
  await page.locator('[data-ft-q]').fill('Максим');
  await click(page, '[data-ft-pick="5"]');
  await click(page, '[data-ft-create]');
  await toast(page, 'Родительские связи изменились');
  await expect(page.locator('.ft-add')).toContainText('Николай');
  await expect(page.locator('[data-ft-child-change]')).toBeFocused();
});

test('дерево проверяет состояние связи после отказа удаления', async ({ page }) => {
  await tree(page);
  await page.route(root, r => r.fulfill({ json: { ...family, links: links.filter(l => l.id !== 53) } }));
  await page.route('**/api/stays/guest-links/53', r => fail(r, 'Связь не найдена', 404));
  await click(page, '[data-ft-del="53"]');
  await toast(page, 'Связь не найдена');
  await expect(page.locator('[data-ft-del="53"]')).toHaveCount(0);
});

for (const count of [0, 1, 6, 7]) {
  test('батлер видит доступных вторых родителей без чтения карточек, кандидатов ' + count, async ({ page }) => {
    await page.evaluate(() => { window.state.perms = window.state.perms.filter(p => p !== 'stays.edit'); });
    const candidates = Array.from({ length: count }, (_, i) => ({
      id: i + 2, name: 'Гость ' + i, editable: true, can_open_card: true,
    }));
    const data = { people: [people[0], ...candidates], kin: [], parents: [],
      links: candidates.map(({ id }) => ({ a: 1, b: id, id, kind: 'partner', former: false, editable: true })) };
    await page.route(root, r => r.fulfill({ json: data }));
    const profileRequests = [];
    await page.route(/\/api\/stays\/guests\/\d+$/, r => {
      profileRequests.push(r.request().url());
      return r.fulfill({ json: candidates.find(p => r.request().url().endsWith('/' + p.id)) });
    });
    await tree(page);
    await click(page, '[data-ft-add=child]');
    await click(page, '[data-ft-child-mode=new]');
    await expect(page.locator('[data-ft-second-q]')).toBeVisible();
    expect(profileRequests).toHaveLength(0);
    await expect(page.locator('[data-ft-second-pick]')).toHaveCount(count);
    expect(await page.locator('[data-ft-second-pick]').evaluateAll(nodes => nodes.map(n => Number(n.dataset.ftSecondPick))))
      .toEqual(candidates.map(p => p.id));
  });
}

for (const colorScheme of ['light', 'dark']) {
  test('клавиатура и доступность редактора ребёнка, ' + colorScheme, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await page.route('**/api/stays/guests/1/links', r => r.fulfill({ json: {} }));
    await tree(page);
    await expect(page.locator('[data-ft-del="52"]')).toHaveAccessibleName(/Удалить связь.*Вера/);
    await expect(page.locator('[data-ft-del="53"]')).toHaveAccessibleName(/Удалить связь.*Ирина/);
    const trigger = page.locator('[data-ft-add=child]');
    await trigger.press('Enter');
    await expect(page.locator('[data-ft-q]')).toBeFocused();
    await page.locator('[data-ft-cancel]').press('Enter');
    await expect(trigger).toBeFocused();
    await trigger.press('Enter');
    await page.locator('[data-ft-child-mode=new]').press('Enter');
    await expect(page.locator('[data-ft-last]')).toBeVisible();
    // При переключении режима обе кнопки меняют цвет текста и фона.
    await page.locator('[data-ft-child-mode]').evaluateAll(buttons =>
      Promise.all(buttons.flatMap(button => button.getAnimations().map(animation => animation.finished))));
    const scan = await new AxeBuilder({ page }).include('.ft')
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    expect(scan.violations.map(v => [v.id, v.nodes[0].target])).toEqual([]);
    await page.locator('[data-ft-last]').fill('Иванов');
    await page.locator('[data-ft-create]').press('Enter');
    await expect(page.locator('[data-ft-create]')).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });
}

test('на схеме Esc и отмена возвращают фокус, после исчезновения кнопки доступен тот же гость', async ({ page }) => {
  await canvas(page);
  await expect(page.locator('[data-family-control=union-remove-52]')).toHaveAccessibleName(/Вера.*Брак/);
  await expect(page.locator('[data-family-control=union-remove-53]')).toHaveAccessibleName(/Ирина.*Брак завершён/);
  const trigger = page.locator('[data-family-control=person-1]');
  await trigger.press('Enter');
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
  await trigger.press('Enter');
  await page.getByRole('button', { name: 'Ребёнок', exact: true }).press('Enter');
  await page.locator('[data-ft-cancel]').press('Enter');
  await expect(trigger).toBeFocused();
  await trigger.press('Enter');
  await page.getByRole('button', { name: 'Ребёнок', exact: true }).press('Enter');
  await click(page, '[data-ft-child-mode=new]');
  await page.locator('[data-ft-last]').fill('Иванов');
  await page.route('**/api/stays/guests/1/links', r => r.fulfill({ json: {} }));
  await page.route(root, r => r.fulfill({ json: { ...family, people: people.map(p => ({ ...p, editable: false })) } }));
  await page.locator('[data-ft-create]').press('Enter');
  await expect(trigger).toHaveCount(0);
  await expect(page.locator('[data-family-person="1"]')).toBeFocused();
});
