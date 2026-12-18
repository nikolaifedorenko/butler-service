import { expect, test } from './fixtures.mjs';
import { login } from './helpers.mjs';

test.use({ serviceWorkers: 'block' });

test('форматы значений, короткие цвета, инициалы, пустые поля и контакты с одним каналом связи', async ({ page }) => {
  await page.goto('/');
  const result = await page.evaluate(async () => {
    const core = await import('/static/js/core.js');
    const { html, render } = await import('/static/js/ui/html.js');
    const { textInput, optionView } = await import('/static/js/ui/form.js');
    const { contactsView } = await import('/static/js/modules/timesheet_common.js');
    const host = document.createElement('div');
    render(html`${textInput('sample', null)}<select>${optionView(null, 'Нет', null)}</select>
      ${contactsView({ telegram: '@sample' })}${contactsView({ phone: '+7 (900) 123-45-67', telegram: '' })}`, host);
    const previous = core.serverShiftMs;
    core.syncServerClock('invalid');
    return {
      clock: core.serverShiftMs === previous,
      absent: [core.esc(null), core.initials(''), core.durationRu(null)],
      colors: [core.withAlpha(null, 0.8), core.withAlpha('#123', 0.5), core.textOn('#000'), core.textOn(null)],
      roles: ['admin', 'new-role', ''].map(core.roleTitle),
      fields: [host.querySelector('input').value, host.querySelector('select').value],
      contacts: Array.from(host.querySelectorAll('a'), a => a.href),
    };
  });
  expect(result).toEqual({
    clock: true, absent: ['', '', '0 минут'],
    colors: ['rgba(136, 136, 136, 0.8)', 'rgba(17, 34, 51, 0.5)', '#ffffff', '#0b1220'],
    roles: ['Администратор', 'new-role', '—'], fields: ['', ''], contacts: ['https://t.me/sample', 'tel:+79001234567'],
  });
});

test('неизвестная тема возвращает системный режим, при сокращении движения уведомление не затухает', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.clock.install();
  await page.goto('/');
  await page.locator('#login-screen').waitFor();
  await page.evaluate(() => {
    window.butlerTheme.set('dark');
    window.butlerTheme.set('unknown');
    window.toast('Проверка уведомления');
  });
  await expect(page.locator('html')).toHaveAttribute('data-theme-mode', 'auto');
  await page.clock.fastForward(4700);
  await expect(page.locator('.toast')).toHaveCSS('opacity', '1');
  await page.clock.fastForward(500);
  await expect(page.locator('.toast')).toHaveCount(0);
});

test('до входа нельзя открыть диалог, боковую панель или запустить переход', async ({ page }) => {
  await page.goto('/');
  await page.locator('#login-screen').waitFor();
  const view = await page.evaluate(async () => {
    const { openModal, openDrawer, adoptAuthContext, publishAuthContext, authContextSnapshot, authContextIsCurrent } =
      await import('/static/js/core.js');
    const previous = window.state.view;
    openModal({ title: 'Окно' });
    openDrawer({ title: 'Панель' });
    window.navigate('marks');
    document.querySelector('#logout-btn').click();
    const before = authContextSnapshot();
    adoptAuthContext('legacy');
    const valid = authContextIsCurrent(authContextSnapshot());
    adoptAuthContext();
    publishAuthContext();
    const after = authContextSnapshot();
    return { same: previous === window.state.view, valid, cleared: after.context, changed: after.eventId !== before.eventId };
  });
  expect(view).toEqual({ same: true, valid: true, cleared: null, changed: true });
  await expect(page.locator('#drawer-backdrop')).toBeHidden();
  await expect(page.locator('#modal-backdrop')).toBeHidden();
});

test('поставщик палитры заменяется по ключу, управление с клавиатуры и мыши согласовано', async ({ page }) => {
  await login(page, 'admin');
  const lifecycle = await page.evaluate(async () => {
    const { registerPaletteProvider, paletteProviders } = await import('/static/js/registry.js');
    const { paletteRegister } = await import('/static/js/ui/palette.js');
    paletteRegister({ id: 'probe', title: 'Проверка палитры', run() {} });
    const provider = { id: 'probe', search: () => [{ short: 'Кратко' }, { id: 42 }], activate: item => window.toast(String(item.id)) };
    const remove = registerPaletteProvider({ ...provider });
    const drop = registerPaletteProvider(provider);
    remove();
    const replaced = paletteProviders().includes(provider);
    drop();
    const removed = !paletteProviders().includes(provider);
    registerPaletteProvider(provider);
    return [replaced, removed];
  });
  expect(lifecycle).toEqual([true, true]);
  await page.keyboard.press('Control+k');
  const input = page.locator('#palette-q');
  const rows = page.locator('.palette-item');
  await expect(rows.filter({ hasText: 'Проверка палитры' })).toContainText('действие');
  await input.fill('zzprobe');
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText('Кратко');
  await input.press('ArrowDown');
  await expect(rows.last()).toHaveAttribute('aria-selected', 'true');
  await input.press('ArrowUp');
  await expect(rows.first()).toHaveAttribute('aria-selected', 'true');
  await rows.last().hover();
  await expect(rows.last()).toHaveAttribute('aria-selected', 'true');
  await input.press('Enter');
  await expect(page.locator('#toast-host')).toContainText('42');
});

test('пустая выдача палитры игнорирует Enter, закрытие возвращает фокус к доступной кнопке окна', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { html } = await import('/static/js/ui/html.js');
    window.openModal({ title: 'Карточка', body: html`<button id="origin">Удалить строку</button>` });
    document.querySelector('#origin').focus();
  });
  await page.keyboard.press('Control+k');
  const input = page.locator('#palette-q');
  await input.fill('z');
  await input.press('Enter');
  await expect(input).toBeVisible();
  await page.evaluate(() => document.querySelector('#origin').remove());
  await page.locator('#palette-backdrop').click({ position: { x: 2, y: 2 } });
  await expect(page.locator('#modal .x')).toBeFocused();
});

test('длинная боковая панель без подвала сохраняет обход клавишей Tab и закрывается по фону', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { openDrawer } = await import('/static/js/core.js');
    const { html } = await import('/static/js/ui/html.js');
    openDrawer({ title: 'История', body: html`<div style="height:3000px">Длинное описание</div>` });
  });
  await page.keyboard.press('Tab');
  await expect(page.locator('#drawer .drawer-body')).toBeFocused();
  await page.locator('#drawer-backdrop').click({ position: { x: 2, y: 2 } });
  await expect(page.locator('#drawer-backdrop')).toBeHidden();
});

test('категории можно получить до отрисовки навигации, диалог без подложки не перехватывает Tab после удаления', async ({ page }) => {
  await page.goto('/');
  await page.locator('#login-screen').waitFor();
  const result = await page.evaluate(async () => {
    const { renderCategoryFooter } = await import('/static/js/app.js');
    const { pushOverlay, removeOverlay, state } = await import('/static/js/core.js');
    renderCategoryFooter([{ code: 'Н', start: '22:00', end: '06:00' }]);
    const modal = document.createElement('dialog');
    modal.id = 'hint-dialog';
    document.body.append(modal);
    pushOverlay(modal.id, () => modal.close(), () => false);
    modal.remove();
    const tab = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true });
    document.dispatchEvent(tab);
    removeOverlay(modal.id);
    return [state.timeCategories[0].code, tab.defaultPrevented, document.querySelector('#app').inert];
  });
  expect(result).toEqual(['Н', false, false]);
});

test('палитра сохраняет описание результата без идентификатора и пустое имя не совпадает с запросом', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { registerPaletteProvider } = await import('/static/js/registry.js');
    const { paletteRegister } = await import('/static/js/ui/palette.js');
    paletteRegister({ id: 'empty', title: '', hint: 'Без названия', run() {} });
    registerPaletteProvider({ id: 'note', search: () => [{ detail: 'Текст примечания' }], activate() {} });
  });
  await page.keyboard.press('Control+k');
  await page.locator('#palette-q').fill('примечание');
  await expect(page.locator('.palette-list')).toContainText('Текст примечания');
  await expect(page.locator('.palette-list')).not.toContainText('Без названия');
});

test('выход в другой вкладке до запуска отложенного поиска не передаёт запрос поставщикам', async ({ page }) => {
  await login(page, 'admin');
  await page.evaluate(async () => {
    const { registerPaletteProvider } = await import('/static/js/registry.js');
    window.queries = [];
    registerPaletteProvider({ id: 'probe', search(q) { window.queries.push(q); return []; }, activate() {} });
  });
  await page.keyboard.press('Control+k');
  await page.locator('#palette-q').evaluate(input => {
    input.value = 'Смирнов';
    // Подменяем только момент выхода. Если записать его сразу после ввода,
    // фоновый запрос может первым заметить выход и отменить таймер поиска.
    const schedule = window.setTimeout;
    try {
      window.setTimeout = (search, delay, ...args) => {
        window.setTimeout = schedule;
        return schedule(() => {
          // Соседняя вкладка записала выход, событие storage ещё не доставлено.
          localStorage.setItem('butler.auth-context.v1', JSON.stringify({ context: null, eventId: crypto.randomUUID() }));
          return search(...args);
        }, delay);
      };
      input.dispatchEvent(new Event('input', { bubbles: true }));
    } finally {
      window.setTimeout = schedule;
    }
  });
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#palette')).toBeEmpty();
  expect(await page.evaluate(() => window.queries)).toEqual([]);
});
