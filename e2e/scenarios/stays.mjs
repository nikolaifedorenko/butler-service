/* Сценарий модуля «Шахматка»: настоящий браузер + РЕАЛЬНЫЙ сервер, без браузера (как settings_scenario).

Проходит пользовательские пути модуля (docs/superpowers/specs/2026-10-23-stays-chessboard-design.md):
  1. экраны Настроек: фонд и категории, сопровождение, настраиваемые поля, метки;
  2. шахматка объектов: бронь формой с предпросмотром, вытеснение чужой брони, 409, карточка;
  3. батлеры: назначение шаблоном → «вне смены» → «Добавить смену» → табло дня;
  2а. месяц: ◀ ▶ (гонка быстрой смены), общий с Табелем, «Сегодня» с подсветкой колонки;
  4. фильтры по дереву и флагам, разделы дерева, сортировка, «Загрузка» (8 строк узла, % / штуки),
     полный фонд на шахматке; под другими логинами — смоук вкладок и «Мои гости»;
  5. блок/OOO, совместное проживание, карточка гостя со связями, особые даты, сопровождающие, поля;
  6. сохранённые наборы фильтров (localStorage, без хранилища — пустой список);
  7. флаг и выбытие объекта с середины месяца: «вне фильтра» / «нет в фонде», полосы не скрыты;
  8. вкладка «Брони»: свой период, сортировка «Выезд ↓», «Показать ещё», карточка по клику,
     лимит 366 дней, экранирование; у уровня «занятость» вкладки нет;
  9. раздел «Гости»: поиск, фильтр «день рождения», карточка по клику, объединение дублей
     с предпросмотром «что перенесётся»;
 10. семейное дерево: + ребёнок Ивану и Марии → «правнук» у бабушки Ивана, перецентровка,
     третий родитель — тост с текстом сервера, «бывшие», удаление связи; в карточке брони —
     дерево только для чтения (и под логином уровня «с фамилиями»);
 13. вкладки «Блоки» и «OOO»: карточка с сеткой, помощник, выделение, правка ночей, нехватка,
     отказ овербукинга (ответ подменён), список OOO с фильтром по узлу.
 12. OOO и блоки на шахматке (полосы, слоты не перетаскиваются, клик — карточка блока), овербукинг
     в «Не распределено», «Свободно» −1 в «Загрузке», OOO и овербукинг на табло дня.

Запуск: npx playwright test --project=scenarios -g «Шахматка». Каждая проверка — строка отчёта; тест падает, если провалена хоть одна. */

/* Сценарий выполняется ВНУТРИ страницы настоящего браузера (page.evaluate): функция сериализуется,
   поэтому не обращается к внешним именам. Вход выполняет вызывающий тест; сеть — настоящий fetch
   страницы (cookie и CSRF-заголовок ставит браузер и api() приложения). */
export async function staysScenario({ DEMO_PASSWORD, ADMIN_PASSWORD, LOGIN = 'admin' } = {}) {
  /* внутренние имена интерфейса — из тех же модулей, что исполняет страница */
  const MODS = {
    core: await import('/static/js/core.js'), app: await import('/static/js/app.js'),
    stays: await import('/static/js/modules/stays.js'), filters: await import('/static/js/modules/stays_filters.js'),
    forms: await import('/static/js/modules/stays_forms.js'), bookings: await import('/static/js/modules/stays_bookings.js'),
    guests: await import('/static/js/modules/stays_guests.js'), board: await import('/static/js/modules/stays_board.js'),
    mine: await import('/static/js/modules/stays_mine.js'),
  };
  const consoleErrors = [];
  window.addEventListener('error', e => consoleErrors.push('[window.onerror] ' + String(e.error?.stack || e.message).split('\\n')[0]));
  window.addEventListener('unhandledrejection', e => consoleErrors.push('[unhandledrejection] ' + String(e.reason?.message || e.reason)));
  const csrf = () => (document.cookie.match(/(?:^|; )tt_csrf=([^;]*)/) || [])[1] || '';
  const netLog = [];
  /* что запрашивал интерфейс: путь, статус и тело ответа, если это файл (скачивания) */
  const requests = [];
  const nativeFetch = window.fetch.bind(window);
  let delayRule = null;
  /* подмена ответа сервера: stub(url, init, real) возвращает Response либо null — тогда запрос идёт как есть */
  let fetchStub = null;
  let inflight = 0;      // запросы интерфейса в полёте: по ним «idle» понимает, что вид дорисовался     // { test(url), ms } — имитация медленного ответа на выбранный запрос
  window.fetch = async (url, init = {}) => {
    inflight++;
    let res;
    try {
      res = fetchStub ? await fetchStub(String(url), init, () => nativeFetch(url, init)) : null;
      res = res || await nativeFetch(url, init);
    } finally { inflight--; }
    if (delayRule && delayRule.test(String(url))) await new Promise(r => setTimeout(r, delayRule.ms));
    const ct = res.headers.get('content-type') || '';
    let buf = null;
    if (!/json|text|html/.test(ct)) { try { buf = new Uint8Array(await res.clone().arrayBuffer()); } catch { buf = null; } }
    const u = new URL(url, location.href);
    requests.push({ method: init.method || 'GET', path: u.pathname + u.search, status: res.status, buf });
    return res;
  };
  /* запрос к API от имени вошедшего пользователя: тот же формат ответа, что у прежнего прокси */
  async function proxy(method, url, { body, headers } = {}) {
    const res = await nativeFetch(url, { method, body, credentials: 'same-origin',
      headers: { ...(headers || {}), ...(method === 'GET' ? {} : { 'X-CSRF-Token': decodeURIComponent(csrf()) }) } });
    const raw = new Uint8Array(await res.arrayBuffer());
    const text = new TextDecoder().decode(raw);
    netLog.push(`${method} ${url} → ${res.status}`);
    return { status: res.status, ok: res.ok, headers: res.headers, raw, text: async () => text, json: async () => JSON.parse(text) };
  }
const $ = s => window.document.querySelector(s);
  const $$ = s => [...window.document.querySelectorAll(s)];
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const text = s => ($(s)?.textContent || '').replace(/\s+/g, ' ').trim();
  const click = el => el?.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
  const change = (el, value) => { if (!el) return; if (value !== undefined) el.value = value;
    el.dispatchEvent(new window.Event('change', { bubbles: true })); };
  const input = (el, value) => { if (!el) return; if (value !== undefined) el.value = value;
    el.dispatchEvent(new window.Event('input', { bubbles: true })); };
  
  let failed = 0, passed = 0;
  function check(name, cond, extra = '') {
    if (cond) { passed++; console.log(`  ✓ ${name}`); }
    else { failed++; console.log(`  ❌ ${name}${extra ? ' — ' + extra : ''}`); }
  }
  /* контент раздела загружен: ни текста «Загрузка…», ни скелетона
     (атмосфера 23.11.2026 заменила текст скелетонами — ждать нечего) */
  const staysReady = host => !$(`#${host} .skel-wrap`) && !text(`#${host}`).includes('Загрузка…');
  async function waitFor(fn, ms = 12000) {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(150); }
    return false;
  }
  /* сохранение на медленном CI дольше любой фиксированной паузы — опрашиваем API, пока условие не выполнится */
  async function pollApi(url, ok, ms = 12000) {
    const t0 = Date.now();
    for (;;) {
      const body = (await apiJson('GET', url)).body;
      if (ok(body) || Date.now() - t0 >= ms) return body;
      await sleep(200);
    }
  }
  async function go(screen) {
    click($(`#st-nav [data-st="${screen}"]`));
    await waitFor(() => {
      const t = text('#st-body');
      return t && !t.includes('Загрузка…') && !$('#st-body .skel-wrap');
    });
  }
  async function apiJson(method, url, body) {
    const r = await proxy(method, url, { body: body ? JSON.stringify(body) : undefined,
      headers: body ? { 'Content-Type': 'application/json' } : {} });
    return { status: r.status, body: JSON.parse((await r.text()) || 'null') };
  }
  /* «Сегодня» в часовом поясе СЕРВЕРА (APP_TZ), а не раннера: иначе в CI (UTC) около 21–24 UTC дата
     сценария — вчера по Москве, и черновик фонда с valid_from в прошлом отклоняется */
  const SERVER_TZ = 'Europe/Moscow';
  function serverToday() {
    return new Intl.DateTimeFormat('en-CA', { timeZone: SERVER_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
  }
  const uniq = Date.now().toString(36).slice(-5).toUpperCase();
  const addDays = (iso, n) => new Date(Date.parse(iso + 'T00:00:00Z') + n * 86400000).toISOString().slice(0, 10);
  const monthTitle = () => (MODS.core.MONTHS[MODS.core.state.month - 1] + " " + MODS.core.state.year);
  
  /* Месяц видов — общий state.year / state.month (§6): открыть месяц даты iso на вкладке tab */
  async function openMonth(iso, tab = 'units') {
    const [y, m] = iso.split('-').map(Number);
    MODS.core.state.year = y; MODS.core.state.month = m;
    click($(`#view-stays [data-stab="${tab}"]`));
    await idle();
    return waitFor(() => !!$(`#view-stays [data-stab="${tab}"][aria-pressed=true]`)
      && !!$(`#stays-body .sb-head [data-day="${iso.slice(0, 8)}01"]`)
      && (tab !== 'units' || !!$('#stays-body .sf-panel')));
  }
  /* фильтр меняет разметку целиком: ждём новую (иначе следующий шаг уйдёт в старую панель) */
  /* вид на шаблонах lit не пересоздаёт панель фильтров (поле поиска живёт между перерисовками), поэтому
     «перерисовалось» — это «запросы закончились»: выдерживаем паузу и ждём, пока спиннер скрыт */
  async function idle() {
    await sleep(300);
    /* запросов нет и спиннера нет подряд дважды: между двумя запросами цепочки (фонд → сетка) пауза мала */
    const ok = await waitFor(() => inflight === 0 && $('#loading')?.classList.contains('hidden') !== false);
    await sleep(150);
    return ok && inflight === 0;
  }
  async function setCheck(sel, on) {
    const el = $(sel);
    if (!el) return false;
    el.checked = on;
    change(el);
    return idle();
  }
  async function resetFilters() {
    const old = $('#sf-reset');
    click(old);
    return idle();
  }
  
  /* Категория с объектами — черновиком фонда с сегодня и публикацией (старый CRUD /categories,
     /units заменён версиями фонда; экран фонда в Настройках — Task 3.1) */
  async function fundCategory(code, labels, validFrom, escorted = true) {
    const today = serverToday();
    const d = await apiJson('POST', '/api/stays/fund/draft', { valid_from: validFrom || today });
    if (d.status !== 200) throw new Error(`черновик фонда (create): ${d.status} ${JSON.stringify(d.body)}`);
    let rev = d.body.rev;
    const step = async (path, body) => {
      const r = await apiJson('POST', '/api/stays/fund/draft/' + path, { draft_id: d.body.id, rev, ...body });
      if (r.status !== 200) throw new Error(`черновик фонда ${path}: ${r.status} ${JSON.stringify(r.body)}`);
      rev = r.body.rev;
      return r.body;
    };
    const kinds = (await apiJson('GET', '/api/stays/fund/snapshot?date=' + today)).body.kinds;
    const villa = kinds.find(k => k.title === 'вилла');
    const cat = await step('categories', { code, title: code, kind_id: villa.id, escorted, weight: 4 });
    const units = [];
    for (const label of labels) units.push({ id: (await step('units', { label, category_id: cat.id })).id, label });
    await step('publish', {});
    return { cat, units };
  }
  
  async function settingsScreens() {
    console.log('\n1 · Настройки шахматки');
    window.navigate('settings');
    await waitFor(() => !!$('#st-nav'));
    const navIds = $$('#st-nav [data-st]').map(b => b.dataset.st);
    for (const id of ['stays_fund', 'stays_escort', 'stays_fields', 'stays_labels']) {
      check(`экран «${id}» в навигации`, navIds.includes(id));
    }
  
    await go('stays_fund');
    check('фонд: экран отрисован', await waitFor(() => !!$('#fund-view')
      && !!$('[data-fund-tab=directories]') && !!$('[data-fund-tab=units]')));
    click($('.fund-v2 header button'));
    await waitFor(() => !$('.fund-v2'));
    await go('stays_escort');
    check('сопровождение: экран отрисован', /Сопровождают гостей/.test(text('#st-body')));
    click($('#se-seed'));
    check('«Заполнить по должности» добавило батлеров',
      await waitFor(() => $$('#st-body [data-escort]').some(cb => cb.checked)));
    input($('#se-limit'), '9');
    click($('#se-save'));
    const st = (await pollApi('/api/stays/fund', b => b.settings?.daily_limit === 9)).settings;
    check('лимит сохранён', st.daily_limit === 9, JSON.stringify(st));
    await apiJson('PUT', '/api/stays/settings', { ...st, daily_limit: 8 });
  
    await go('stays_fields');
    click($('#sfl-add'));
    check('форма поля открылась', await waitFor(() => !!$('#sfl-code')));
    input($('#sfl-code'), 'club' + uniq.toLowerCase()); input($('#sfl-title'), 'Клуб ' + uniq);
    change($('#sfl-kind'), 'choice'); input($('#sfl-choices'), 'Gold\nPlatinum');
    $('#sfl-searchable').checked = true;
    click($('[data-save]'));
    check('поле со списком сохранено', await waitFor(() => text('#st-body').includes('Клуб ' + uniq)));
  
    await go('stays_labels');
    click($('#slb-add'));
    check('форма метки открылась', await waitFor(() => !!$('#slb-title')));
    input($('#slb-title'), 'Метка ' + uniq);
    click($('[data-save]'));
    check('метка сохранена', await waitFor(() => text('#st-body').includes('Метка ' + uniq)));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#st-body').innerHTML));
  }
  
  async function unitsBoard() {
    console.log('\n2 · Шахматка объектов');
    check('ordinal совпадает с Python date.toordinal()',
      [[2026, 9, 1, 739860], [2000, 2, 29, 730179], [1970, 1, 1, 719163], [2029, 12, 31, 741077]]
        .every(([y, m, d, o]) => MODS.stays.staysOrdinal(y, m, d) === o));
    const code = 'SB' + uniq;
    const { cat, units: [u1, u2] } = await fundCategory(code, [code + '-1', code + '-2']);
    const guest = 'Сценарный' + uniq;
    await apiJson('POST', '/api/stays/guests', { last_name: guest });
  
    window.navigate('stays');
    check('вкладки шахматки', await waitFor(() => $$('#view-stays [data-stab]').length === 7));
    /* панель фильтров появляется после загрузки фонда и шахматки: в медленном CI сценарий
       менял фильтры раньше — change() уходил в пустоту */
    check('шахматка отрисована (месяц и панель фильтров)', await waitFor(() => $('#sm-label') && $('.sf-panel')));
    check('выбор «7 / 14 / 31 дн.» и даты убран', !$('#sb-days') && !$('#sb-first'));
    check('месяц шахматки — общий месяц разделов', text('#sm-label') === monthTitle(), text('#sm-label'));
    /* гонка месяцев: ▶ ▶ подряд; ответ за февраль приходит ПОЗЖЕ мартовского — на экране
       должен остаться март (loadGenerationFor) */
    await openMonth('2030-01-01');
    delayRule = { test: u => u.startsWith('/api/stays/board/units') && u.includes('first=2030-02-01'), ms: 1500 };
    click($('#sm-next'));
    await sleep(150);                             // февраль ушёл и «висит»
    click($('#sm-next'));
    await sleep(2000);                            // запоздавший февраль тоже пришёл
    delayRule = null;
    check('быстрая смена месяцев: на экране последний выбранный', await waitFor(() => !!$('.sb-head [data-day="2030-03-01"]'))
      && !$('.sb-head [data-day="2030-02-01"]') && text('#sm-label') === 'март 2030', text('#sm-label'));
    check('месяц целиком — 31 колонка', $$('#stays-body .sb-head [data-day]').length === 31);
    click($('#sm-prev'));
    await waitFor(() => !!$('.sb-head [data-day="2030-02-01"]'));
    click($('#sm-prev'));
    check('◀ ◀ — снова январь', await waitFor(() => !!$('.sb-head [data-day="2030-01-01"]')));
    check('фильтр категории — галочкой', await setCheck(`[data-sf-cat="${cat.id}"]`, true));
    check('строки объектов категории', await waitFor(() => $$('#view-stays [data-unit-row]').length === 2));
    /* месяц общий с Табелем: ▶ здесь — Табель на том же месяце; ◀ в Табеле — шахматка тоже */
    click($('#sm-next'));
    check('шахматка отрисовала февраль', await waitFor(() =>
      text('#sm-label') === 'февраль 2030' && !!$('#view-stays.active .sb-head [data-day="2030-02-01"]')));
    window.navigate('timesheet');
    check('Табель открылся на месяце шахматки', await waitFor(() => text('#tb-label') === 'февраль 2030'), text('#tb-label'));
    click($('#tb-prev'));
    await waitFor(() => text('#tb-label') === 'январь 2030');
    window.navigate('stays');
    check('шахматка — на месяце Табеля', await waitFor(() =>
      text('#sm-label') === 'январь 2030' && !!$('#view-stays.active .sb-head [data-day="2030-01-01"]')));
    await waitFor(() => $$('#view-stays [data-unit-row]').length === 2);
    /* «Сегодня» — текущий месяц, колонка дня подсвечена */
    click($('#sm-today'));
    const today = serverToday();
    check('«Сегодня»: текущий месяц и подсветка колонки', await waitFor(() =>
      !!$(`.sb-head [data-day="${today}"].today.flash-today`)), text('#sm-label'));
    await openMonth('2030-01-01');
  
    click($('#sb-new'));
    check('форма брони открылась', await waitFor(() => !!$('#rf-check-in')));
    input($('#rf-number'), 'A' + uniq);
    change($('#rf-category'), String(cat.id));
    check('«Оплата за» — список категорий, следует за категорией брони', $('#rf-paid')?.tagName === 'SELECT'
      && $('#rf-paid').value === String(cat.id) && !$('#rf-purpose'));
    change($('#rf-check-in'), '2030-01-03');
    change($('#rf-check-out'), '2030-01-07');
    input($('#rf-guest-q'), guest);
    check('подбор гостя нашёл гостя', await waitFor(() => !!$('[data-pick-guest]')));
    click($('[data-pick-guest]'));
    check('гость в составе', await waitFor(() => text('#rf-occupants').includes(guest)));
    click($('#rf-preview'));
    check('предпросмотр показал объект', await waitFor(() => text('#rf-preview-out').includes(code + '-1')),
      text('#rf-preview-out'));
    click($('[data-save]'));
    check('полоса брони на шахматке', await waitFor(() =>
      $$('#view-stays [data-bar]').some(b => b.textContent.includes(guest))));
  
    const a = (await apiJson('GET', '/api/stays/board/units?first=2030-01-01&last=2030-01-14&category_ids=' + cat.id))
      .body.bars.find(b => b.number === 'A' + uniq);
    // во втором объекте тоже выезд 07.01 — правило HK (часть 2 §4.3) не уводит B из первого объекта
    await apiJson('POST', '/api/stays/reservations', { number: 'C' + uniq, check_in: '2030-01-05',
      check_out: '2030-01-07', category_id: cat.id });
    const b = (await apiJson('POST', '/api/stays/reservations', { number: 'B' + uniq, check_in: '2030-01-07',
      check_out: '2030-01-10', category_id: cat.id })).body.result;
    check('вторая бронь встала в тот же объект', b.segments[0].unit_id === u1.id);
    click($(`#view-stays [data-bar="${a.reservation_id}"]`));
    check('карточка брони открылась', await waitFor(() => /История изменений/.test(text('#modal'))));
    click($('#rc-edit'));
    check('форма правки открылась', await waitFor(() => $('#rf-check-out')?.value === '2030-01-07'));
    change($('#rf-check-out'), '2030-01-08');
    change($('#rf-unit-0'), String(u1.id));
    click($('#rf-preview'));
    check('предпросмотр: чужая бронь сдвигается', await waitFor(() =>
      text('#rf-preview-out').includes('B' + uniq) && text('#rf-preview-out').includes(code + '-2')),
    text('#rf-preview-out'));
  
    const cur = (await apiJson('GET', '/api/stays/reservations/' + a.reservation_id)).body;
    const parallel = await apiJson('PUT', '/api/stays/reservations/' + a.reservation_id,
      { ...cur, note: 'параллельная правка' });
    check('сохранение из другого запроса отклонено, пока форма правки открыта',
      parallel.status === 409 && parallel.body.detail?.edit_lease === true, JSON.stringify(parallel));
    const unchanged = (await apiJson('GET', '/api/stays/reservations/' + a.reservation_id)).body;
    check('отклонённый запрос не изменил бронь', unchanged.version === cur.version && unchanged.note === cur.note);
    click($('[data-close]'));
  
    /* «Перенести» на полосе: выбор объекта → предпросмотр → сохранение (§6, §4.6) */
    window.navigate('stays');                       // бронь B создана через API — перерисовать шахматку
    await waitFor(() => !!$(`#view-stays [data-bar="${b.id}"]`));
    click($(`#view-stays [data-bar="${b.id}"]`));
    check('карточка второй брони', await waitFor(() => !!$('[data-move-seg="0"]')));
    click($('[data-move-seg="0"]'));
    check('диалог «Перенести» открылся', await waitFor(() => !!$('#tf-unit')));
    change($('#tf-unit'), String(u2.id));
    click($('#rf-preview'));
    check('предпросмотр переноса', await waitFor(() => text('#rf-preview-out').includes(code + '-2')), text('#rf-preview-out'));
    click($('[data-save]'));
    check('бронь перенесена в другой объект', await waitFor(() =>
      !!$(`#view-stays [data-unit-row="${u2.id}"] [data-bar="${b.id}"]`)));
    $('#view-stays .sb-exports > summary').click();
    check('меню выгрузки раскрылось', await waitFor(() => !!$('#view-stays .sb-exports[open]')));
    check('кнопки выгрузки на шахматке', $('#sb-xlsx-anon')?.getClientRects().length && $('#sb-xlsx-full')?.getClientRects().length);
    const print = $('#sb-board-pdf')?.nextElementSibling;
    check('печать на шахматке рядом с выгрузками', print?.textContent.trim().startsWith('Печать '));
    const beforePrint = requests.length;
    click(print);
    check('после переноса брони шахматка готова к печати', await waitFor(() => requests.slice(beforePrint)
      .some(r => (r.method === 'GET' && r.path.startsWith('/api/stays/board/units/export?') ||
        r.method === 'POST' && r.path === '/api/docs/print') && r.status === 200)));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  async function butlersAndDay() {
    console.log('\n3 · Батлеры и табло дня');
    const iso = d => d.toISOString().slice(0, 10);
    const base = new Date(serverToday() + 'T00:00:00Z');
    const day = n => iso(new Date(base.getTime() + n * 86400000));
    const code = 'BT' + uniq;
    const { cat } = await fundCategory(code, [code + '-1']);
    const guest = 'Ведомый' + uniq;
    const g = (await apiJson('POST', '/api/stays/guests', { last_name: guest })).body;
    const res = (await apiJson('POST', '/api/stays/reservations', { number: 'C' + uniq, check_in: day(1), check_out: day(7),
      category_id: cat.id, occupants: [{ guest_id: g.id, role: 'main', date_from: day(1), date_to: day(7) }] })).body.result;
    const fund = (await apiJson('GET', '/api/stays/fund')).body;
    const ivanov = fund.escorts.find(e => e.name.startsWith('Иванов'));
    check('Иванов в «Сопровождают гостей»', !!ivanov);
  
    window.navigate('stays');
    await openMonth(day(1));
    await resetFilters();
    await setCheck(`[data-sf-cat="${cat.id}"]`, true);
    check('бронь на шахматке', await waitFor(() => !!$(`#view-stays [data-bar="${res.id}"]`)));
    click($(`#view-stays [data-bar="${res.id}"]`));
    check('кнопка «Назначить батлеров» в карточке', await waitFor(() => !!$('#rc-assign')));
    click($('#rc-assign'));
    check('форма назначения открылась', await waitFor(() => !!$('#cf-kind')));
    change($('#cf-kind'), 'single');
    change($('#cf-b1'), String(ivanov.employee_id));
    click($('#rf-preview'));
    check('предпросмотр: Иванов получает гостя', await waitFor(() => text('#rf-preview-out').includes(guest)), text('#rf-preview-out'));
    click($('[data-save]'));
    await waitFor(() => $('#modal-backdrop').classList.contains('hidden'));
  
    check('шахматка батлеров открылась', await openMonth(day(1), 'butlers'));
    check('батлеры: селектора дней нет, месяц целиком', !$('#bb-days') && !$('#bb-first')
      && !!$(`#stays-body .sb-head [data-day="${day(1).slice(0, 8)}01"]`));
    /* ночи брони C — day(1)…day(6); вне их «вне смены» может давать демо-назначение.
       Ночи могут уйти в следующий месяц — тогда ищем там (▶) */
    const nights = [1, 2, 3, 4, 5, 6].map(day);
    const offCell = () => $$(`[data-bb-emp="${ivanov.employee_id}"][data-warn*="off_shift"]`).find(c => nights.includes(c.dataset.day));
    let offFound = await waitFor(() => !!offCell(), 6000);
    if (!offFound) { click($('#sm-next')); offFound = await waitFor(() => !!offCell()); }
    check('день «вне смены» подсвечен', offFound);
    const offDay = offCell()?.dataset.day;
    click(offCell());
    check('диалог дня батлера', await waitFor(() => !!$('#bb-add-shift')));
    click($('#bb-add-shift'));
    check('смена добавлена — «вне смены» в этот день исчез', await waitFor(() =>
      !!$(`[data-bb-emp="${ivanov.employee_id}"][data-day="${offDay}"]`)
      && !$(`[data-bb-emp="${ivanov.employee_id}"][data-day="${offDay}"]`).dataset.warn.includes('off_shift')));
  
    click($('[data-stab="day"]'));
    check('табло дня открылось', await waitFor(() => !!$('#db-date')));
    change($('#db-date'), offDay);
    await waitFor(() => $('#db-date')?.value === offDay && !!$('[data-dtab="in_house"]'));
    click($('[data-dtab="in_house"]'));
    check('табло: Иванов ведёт гостя', await waitFor(() =>
      $$('#view-stays [data-db-row]').some(r => r.textContent.includes(guest) && r.textContent.includes('Иванов'))));
    check('итоги табло отрисованы', /Заезды/.test(text('#view-stays')) && /Проживают/.test(text('#view-stays')));
  
    /* ручное назначение по дням: снять батлера с первой ночи (§6 «по дням») */
    click($(`#view-stays [data-db-row="${res.id}"]`));
    await waitFor(() => !!$('#rc-assign'));
    click($('#rc-assign'));
    await waitFor(() => !!$('#cf-kind'));
    change($('#cf-kind'), 'manual');
    check('таблица дней в ручном режиме', await waitFor(() => !!$(`[data-cf-day="${day(1)}"]`)));
    change($(`[data-cf-day="${day(1)}"]`), '');
    click($('#rf-preview'));
    check('предпросмотр ручной правки', await waitFor(() => text('#rf-preview-out').includes(guest)), text('#rf-preview-out'));
    click($('[data-save]'));
    const card = await pollApi(`/api/stays/reservations/${res.id}/card`,
      b => b.coverage?.find(c => c.day === day(1))?.butlers.length === 0);
    check('первая ночь без батлера', card.coverage.find(c => c.day === day(1))?.butlers.length === 0);
  
    /* день батлера: «Назначить» бронь на свободный день */
    await openMonth(day(1), 'butlers');
    await waitFor(() => !!$(`[data-bb-emp="${ivanov.employee_id}"][data-day="${day(1)}"]`));
    click($(`[data-bb-emp="${ivanov.employee_id}"][data-day="${day(1)}"]`));
    check('кнопка «Назначить» в дне батлера', await waitFor(() => !!$('#bb-assign')));
    click($('#bb-assign'));
    check('список броней дня без батлера', await waitFor(() => $$('#bb-res option').some(o => o.value === String(res.id))));
    change($('#bb-res'), String(res.id));
    click($('#bb-assign-save'));
    const card2 = await pollApi(`/api/stays/reservations/${res.id}/card`,
      b => b.coverage?.find(c => c.day === day(1))?.butlers.length > 0);
    check('Иванов снова ведёт первую ночь', card2.coverage.find(c => c.day === day(1))?.butlers[0]?.employee_id === ivanov.employee_id);
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  async function occupancyAndFund() {
    console.log('\n4 · Загрузка, фильтры, сортировка, полный фонд');
    const today = serverToday();
    const snap = (await apiJson('GET', '/api/stays/fund/snapshot?date=' + today)).body;
    const root = t => snap.groups.find(g => g.parent_id == null && g.title === t);
    const [korpus, villas, estate] = ['Корпус', 'Винные виллы', 'Имение'].map(root);
    const sea = snap.flags.find(f => f.title === 'Вид на море');
    check('демо-дерево: Корпус, Винные виллы, Имение, флаг «Вид на море»', !!(korpus && villas && estate && sea));
    await openMonth(today);
  
    /* Где: «Корпус» + «Винные виллы» — оба раздела (внутри измерения — «или») */
    await resetFilters();
    await setCheck(`[data-sf-group="${korpus.id}"]`, true);
    await setCheck(`[data-sf-group="${villas.id}"]`, true);
    check('«Корпус» + «Винные виллы» — оба раздела', !!$(`[data-sec="${korpus.id}"]`) && !!$(`[data-sec="${villas.id}"]`)
      && !$(`[data-sec="${estate.id}"]`));
    const rowsOf = gid => $$(`#view-stays [data-unit-row][data-root="${gid}"]`).length;
    check('по умолчанию виллы развёрнуты, корпус свёрнут (строки не в DOM)', rowsOf(villas.id) > 0 && rowsOf(korpus.id) === 0,
      `${rowsOf(villas.id)} / ${rowsOf(korpus.id)}`);
    click($(`[data-sec="${korpus.id}"]`));
    check('клик по разделу — корпус развёрнут', await waitFor(() => rowsOf(korpus.id) > 0));
    const n1 = rowsOf(korpus.id);
    await setCheck(`[data-sf-flag="${sea.id}"]`, true);
    const n2 = rowsOf(korpus.id);
    check('флаг «Вид на море» сужает', n2 > 0 && n2 < n1, `${n1} → ${n2}`);
    check('флаги — значками в строке', $$('#view-stays [data-unit-row] .sb-flag').length >= n2);
  
    /* раскрытие по умолчанию — из справочника видов (expanded): «номер» с «раскрывать» —
       корпус открыт сразу; вернуть как было */
    const room = snap.kinds.find(k => k.title === 'номер');
    const setRoom = expanded => apiJson('PUT', '/api/stays/fund/kinds/' + room.id,
      { title: room.title, sort_order: room.sort_order, expanded });
    check('вид «номер» по умолчанию не раскрывается', room && room.expanded === false, JSON.stringify(room));
    check('вид «номер»: «раскрывать» включено', (await setRoom(true)).status === 200);
    MODS.stays.invalidateStaysFund(); MODS.stays.staysState.collapsed = {};
    await openMonth(today);
    await resetFilters();
    await setCheck(`[data-sf-group="${korpus.id}"]`, true);
    check('expanded у вида — раздел «Корпус» развёрнут сразу', await waitFor(() => rowsOf(korpus.id) > 0),
      String(rowsOf(korpus.id)));
    await setRoom(false);
    MODS.stays.invalidateStaysFund(); MODS.stays.staysState.collapsed = {};
    await openMonth(today);
    await resetFilters();
    await setCheck(`[data-sf-group="${korpus.id}"]`, true);
    check('без expanded — «Корпус» снова свёрнут', await waitFor(() => !!$(`[data-sec="${korpus.id}"]`)) && rowsOf(korpus.id) === 0);
    /* фильтры и раскрытие — как до проверки (на них опираются шаги «Загрузки») */
    await setCheck(`[data-sf-group="${villas.id}"]`, true);
    await setCheck(`[data-sf-flag="${sea.id}"]`, true);
    MODS.stays.staysState.collapsed[String(korpus.id)] = false;
  
    check('«Загрузка» открылась', await openMonth(today, 'occupancy'));
    const [y, m] = today.split('-').map(Number);
    const dim = new Date(Date.UTC(y, m, 0)).getUTCDate();
    check('«Загрузка»: все дни месяца', $$('#stays-body .oc-head [data-day]').length === dim,
      String($$('#stays-body .oc-head [data-day]').length));
    const lines = key => $$(`[data-oc-group="${key}"] .oc-line`).length;
    check('«Итого по выбранному» развёрнут — восемь строк', lines('total') === 8, String(lines('total')));
    check('узел «Корпус» свёрнут — одна строка', lines(korpus.id) === 1, String(lines(korpus.id)));
    click($(`[data-oc-toggle="${korpus.id}"]`));
    check('клик по названию — узел развёрнут, восемь строк', await waitFor(() => lines(korpus.id) === 8));
    click($('[data-oc-toggle="total"]'));
    check('«Итого» свёрнут — одна строка', await waitFor(() => lines('total') === 1));
    check('свёрнутый узел — в процентах', /%|—/.test(text('[data-oc-group="total"] .oc-line')));
    click($('[data-oc-mode="count"]'));
    check('переключатель «штуки»', await waitFor(() => !/%/.test(text('[data-oc-group="total"] .oc-line'))
      && /\d+\/\d+/.test(text('[data-oc-group="total"] .oc-line'))));
    click($('[data-oc-mode="pct"]'));
    const cell = $(`[data-oc-group="${korpus.id}"] [data-oc-living]`);
    check('клетка «Проживают» узла', !!cell);
    const day = cell?.dataset.day;
    click(cell);
    check('клик — шахматка объектов узла', await waitFor(() => $(`[data-sf-group="${korpus.id}"]`)?.checked === true
      && $$('#view-stays [data-unit-row]').length > 0));
    check('… с этого дня (колонка подсвечена)', !!$(`.sb-head [data-day="${day}"]`));
  
    /* сортировка «по загрузке ↓» без группировки — первая строка с максимальной загрузкой */
    await resetFilters();
    change($('#sb-sort'), 'load');
    change($('#sb-dir'), 'desc');
    $('#sb-grouped').checked = false;
    change($('#sb-grouped'));
    await sleep(100);
    const params = (MODS.stays.staysBoardParams().toString());
    const board = (await apiJson('GET', '/api/stays/board/units?' + params)).body;
    const maxLoad = Math.max(...board.units.map(u => u.load));
    const first = $('#view-stays [data-unit-row]');
    check('по загрузке ↓ — первая строка с максимальной загрузкой', first && Number(first.dataset.load) === maxLoad
      && board.units.find(u => String(u.unit_id) === first.dataset.unitRow)?.load === maxLoad, `${first?.dataset.load} / ${maxLoad}`);
    check('без группировки — разделов нет', !$('#view-stays [data-sec]'));
  
    const t0 = Date.now();
    click($('#sm-next'));
    check('полный фонд на шахматке (≥ 440 объектов)', await waitFor(() => !!$(`.sb-head [data-day="${addDays(today.slice(0, 8) + '01', 40).slice(0, 8)}01"]`)
      && $$('#view-stays [data-unit-row]').length >= 440, 20000), String($$('#view-stays [data-unit-row]').length));
    const ms = Date.now() - t0;
    console.log(`  · отрисовка полного фонда за месяц: ${ms} мс`);
    check('полный фонд — быстрее 3 с (вместе с запросом)', ms < 3000, `${ms} мс`);
    change($('#sb-sort'), 'tree');
    change($('#sb-dir'), 'asc');
    $('#sb-grouped').checked = true;
    change($('#sb-grouped'));
  }
  
  /* Сохранённые наборы (§7): localStorage, каждый доступ в try/catch */
  async function savedFilters() {
    console.log('\n6 · Сохранённые наборы фильтров');
    const snap = (await apiJson('GET', '/api/stays/fund/snapshot?date=' + serverToday())).body;
    const villas = snap.groups.find(g => g.parent_id == null && g.title === 'Винные виллы');
    window.navigate('stays');
    await openMonth(serverToday());
    await resetFilters();
    await setCheck(`[data-sf-group="${villas.id}"]`, true);
    /* поиск набирается — перерисовка после паузы не отнимает фокус у поля */
    const search = 'Лебедев';
    const typed = $('#sf-q');
    typed.focus();
    input(typed, search);
    // Кнопка печати снова доступна, когда сетка получила ответ на новый поиск.
    const applied = await waitFor(() => $('#sb-print')?.disabled === false);
    check('поиск: после перерисовки фокус и текст в поле', applied && document.activeElement === typed
      && typed.value === search && MODS.stays.staysState.filters.q === search);
    const name = 'Виллы ' + uniq;
    input($('#sf-save-name'), name);
    click($('#sf-save'));
    check('набор в списке', await waitFor(() => $$('#sf-saved option').some(o => o.value === name)));
    const me = (await apiJson('GET', '/api/auth/me')).body.user;
    const key = 'stays.filters.' + me.id;
    const stored = JSON.parse(window.localStorage.getItem(key) || '[]');
    check('набор в localStorage — под ключом пользователя', stored.some(x => x.name === name && x.filters.group_ids.includes(villas.id)));
    check('в наборе нет поиска и VIP (данные гостей не сохраняются)', stored.every(x => !('q' in x.filters) && !('vip' in x.filters))
      && !window.localStorage.getItem(key).includes(search) && window.localStorage.getItem('stays.filters') === null);
    /* смена пользователя устройства: ни наборов, ни поиска, ни фильтров прежнего */
    click($('#logout-btn'));
    check('выход выполнен', await waitFor(() => !$('#login-screen').classList.contains('hidden')));
    check('вход другим пользователем (sluzhba)', await relogin('sluzhba'));
    window.navigate('stays');
    check('другой пользователь: шахматка с панелью', await waitFor(() => !!$('.sf-panel')));
    check('другой пользователь: наборов прежнего нет', !$$('#sf-saved option').some(o => o.value === name));
    check('другой пользователь: поиск и фильтры пусты', ($('#sf-q')?.value ?? '') === ''
      && (MODS.stays.staysState.filters.q) === '' && (MODS.stays.staysState.filters.group_ids.length) === 0);
    click($('#logout-btn'));
    await waitFor(() => !$('#login-screen').classList.contains('hidden'));
    check('снова admin', await relogin(LOGIN));
    window.navigate('stays');
    await waitFor(() => !!$('.sf-panel') && $$('#sf-saved option').some(o => o.value === name));
    check('admin: свой набор на месте, поиск пуст', $$('#sf-saved option').some(o => o.value === name)
      && ($('#sf-q')?.value ?? '') === '');
    /* «перезагрузка»: память раздела сброшена, набор читается из хранилища */
    MODS.stays.staysState.filters = MODS.stays.staysEmptyFilters(); MODS.stays.invalidateStaysFund();
    window.navigate('stays');
    await idle();
    await waitFor(() => $('.sf-panel') && $(`[data-sf-group="${villas.id}"]`));
    check('после перезагрузки набор — в списке', $$('#sf-saved option').some(o => o.value === name));
    check('после перезагрузки фильтр пуст', $(`[data-sf-group="${villas.id}"]`)?.checked === false);
    const old = $('#sf-saved');
    change(old, name);
    await idle();
    check('выбранный набор применён (без поиска)', $(`[data-sf-group="${villas.id}"]`)?.checked === true
      && $('#sf-q').value === ''
      && $$('#view-stays [data-unit-row]').every(r => r.dataset.root === String(villas.id)));
    change($('#sf-saved'), name);
    click($('#sf-del'));
    check('набор удалён', await waitFor(() => !$$('#sf-saved option').some(o => o.value === name)));
    /* хранилище недоступно (приватный режим, запрет сайта) — пустой список, экран работает */
    const storageDesc = Object.getOwnPropertyDescriptor(window, 'localStorage');
    Object.defineProperty(window, 'localStorage', { configurable: true, get() { throw new Error('denied'); } });
    check('без хранилища — пустой список наборов', (MODS.filters.staysSavedFilters().length) === 0
      && (MODS.filters.staysSaveFilter("x", MODS.stays.staysEmptyFilters())) === false);
    window.navigate('stays');
    await idle();
    check('без хранилища — панель фильтров на месте', await waitFor(() => $('.sf-panel')
      && !!$('#view-stays [data-unit-row]')));
    Object.defineProperty(window, 'localStorage', storageDesc);
  }
  
  /* Флаг с середины месяца (§7, фокус 4): строка показана, полосы до даты не скрыты,
     дни вне фильтра приглушены «вне фильтра», дни без объекта — серые «нет в фонде» */
  async function flagMidMonth() {
    console.log('\n7 · Флаг и выбытие объекта с середины месяца');
    const code = 'FL' + uniq;
    const { cat, units: [u1, u2] } = await fundCategory(code, [code + '-1', code + '-2']);
    const flag = (await apiJson('POST', '/api/stays/fund/flags', { title: 'Флаг ' + uniq })).body;
    const d = await apiJson('POST', '/api/stays/fund/draft', { valid_from: '2035-03-15' });
    let rev = d.body.rev;
    rev = (await apiJson('PUT', '/api/stays/fund/draft/flags', { draft_id: d.body.id, rev, flag_id: flag.id, unit_ids: [u1.id], value: true })).body.rev;
    rev = (await apiJson('DELETE', `/api/stays/fund/draft/units/${u2.id}?draft_id=${d.body.id}&rev=${rev}`)).body.rev;
    const pub = await apiJson('POST', '/api/stays/fund/draft/publish', { draft_id: d.body.id, rev });
    check('версия фонда с 15.03.2035 опубликована', pub.status === 200, JSON.stringify(pub.body));
    const res = (await apiJson('POST', '/api/stays/reservations', { number: 'FL' + uniq, check_in: '2035-03-10',
      check_out: '2035-03-20', category_id: cat.id })).body.result;
    window.navigate('stays');
    await openMonth('2035-03-01');
    await resetFilters();
    await setCheck(`[data-sf-flag="${flag.id}"]`, true);
    const row = `#view-stays [data-unit-row="${u1.id}"]`;
    check('объект с флагом с 15.03 — в фильтре', await waitFor(() => !!$(row)));
    check('дни до 15.03 — «вне фильтра»', !!$(`${row} .sb-off.filtered[data-from="2035-03-01"][data-to="2035-03-14"]`));
    check('полоса брони до 15.03 не скрыта', !!$(`${row} [data-bar="${res.id}"]`));
    await resetFilters();
    await setCheck(`[data-sf-cat="${cat.id}"]`, true);
    check('выбывший объект — серым «нет в фонде» с 15.03',
      await waitFor(() => !!$(`#view-stays [data-unit-row="${u2.id}"] .sb-off.absent[data-from="2035-03-15"][data-to="2035-03-31"]`)));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  /* Форма брони берёт категории из фонда на дату заезда (§5): категория, которой сегодня нет,
     остаётся выбранной и не подменяется первой — иначе сохранение записало бы ложный «апгрейд» */
  async function formFundOnCheckIn() {
    console.log('\n7а · Форма брони: фонд на дату заезда');
    const code = 'FU' + uniq;
    const { cat } = await fundCategory(code, [code + '-1'], '2038-06-01');
    const res = (await apiJson('POST', '/api/stays/reservations', { number: 'FU' + uniq, check_in: '2038-06-05',
      check_out: '2038-06-08', category_id: cat.id })).body.result;
    check('бронь в категории из будущей версии фонда создана', !!res?.id, JSON.stringify(res));
    window.navigate('stays');
    MODS.forms.openReservationForm(res.id);
    check('правка: «Оплата за» остаётся будущей категорией (не первой из списка)', await waitFor(() =>
      $('#rf-paid')?.value === String(cat.id) && $('#rf-category')?.value === String(cat.id)),
    `${$('#rf-paid')?.value} / ${$('#rf-category')?.value}`);
    click($('[data-close]'));
    MODS.forms.openReservationForm();
    check('новая бронь: категории на сегодня — будущей нет', await waitFor(() => !!$('#rf-check-in'))
      && ![...$('#rf-paid').options].some(o => o.value === String(cat.id)));
    change($('#rf-check-in'), '2038-06-05');
    check('дата заезда введена — списки перечитаны по фонду на эту дату', await waitFor(() =>
      [...$('#rf-category').options].some(o => o.value === String(cat.id))
      && [...$('#rf-paid').options].some(o => o.value === String(cat.id))));
    change($('#rf-category'), String(cat.id));
    check('«Оплата за» следует за категорией из версии на дату', $('#rf-paid').value === String(cat.id));
    click($('[data-close]'));
  }
  
  /* Бронь (правила сопровождения §3, §6): VIP-код подставляется из профиля главного гостя (демо: у Орлова —
     «13»), «Сопровождение» сохраняется, архивный код текущей брони виден в списке с пометкой «в архиве» */
  async function escortBookingForm() {
    console.log('\n7б · Форма брони: VIP-код и сопровождение');
    const c13 = (await apiJson('GET', '/api/stays/fund')).body.vip_codes.find(c => c.code === '13');
    const code = 'EF' + uniq;
    const { cat } = await fundCategory(code, [code + '-1', code + '-2']);
    const d1 = addDays(serverToday(), 40), d2 = addDays(serverToday(), 43);
    window.navigate('stays');
    MODS.forms.openReservationForm();
    check('форма брони: поля «VIP-код» и «Сопровождение»', await waitFor(() => !!$('#rf-vip-code') && !!$('#rf-escort')));
    check('«Сопровождение»: по правилам / требуется / не требуется (гость отказался)',
      [...$('#rf-escort').options].map(o => o.textContent).join(' / ') === 'по правилам / требуется / не требуется (гость отказался)');
    input($('#rf-number'), 'EF' + uniq);
    change($('#rf-check-in'), d1);
    await waitFor(() => [...$('#rf-category').options].some(o => o.value === String(cat.id)));
    change($('#rf-category'), String(cat.id));
    change($('#rf-check-out'), d2);
    input($('#rf-guest-q'), 'Орлов');
    const pick = `[data-pick-guest][data-code="${c13?.id}"]`;
    check('подбор гостя: гость с кодом найден', await waitFor(() => !!$(pick)));
    click($(pick));
    check('VIP-код подставлен из профиля главного гостя', await waitFor(() => $('#rf-vip-code').value === String(c13?.id)),
      $('#rf-vip-code').value);
    change($('#rf-escort'), 'required');
    click($('[data-save]'));
    const url = `/api/stays/bookings?first=${d1}&last=${d1}&category_ids=${cat.id}`;
    const row = (await pollApi(url, b => b?.rows?.length > 0)).rows?.[0];
    check('сохранено: код «13» и «требуется»', row?.vip_code === '13' && row?.escort_mode === 'required', JSON.stringify(row));
    await waitFor(() => !$('#rf-vip-code'));
    MODS.forms.openReservationForm(row?.id);
    check('правка: режим и код на месте, подсказка правил — «нужен — код 13»', await waitFor(() =>
      $('#rf-escort')?.value === 'required' && $('#rf-vip-code')?.value === String(c13?.id)
      && /по правилам: нужен — .*код 13/.test(text('#rf-escort-hint'))), text('#rf-escort-hint'));
    click($('[data-close]'));
    // архивный код: остаётся у брони, где стоит, и виден с пометкой; другой брони не предлагается
    const arch = (await apiJson('POST', '/api/stays/vip-codes', { code: '6' + String(Date.now()).slice(-7),
      title: 'Архивный', escorted: false, factor: 1 })).body;
    const kept = (await apiJson('POST', '/api/stays/reservations', { number: 'EA' + uniq, check_in: d1, check_out: d2,
      category_id: cat.id, vip_code_id: arch.id })).body.result;
    await apiJson('PUT', `/api/stays/vip-codes/${arch.id}/archive`, { archived: true });
    await (MODS.stays.staysFund(true));
    MODS.forms.openReservationForm(kept?.id);
    check('архивный код текущей брони — в списке с пометкой «в архиве»', await waitFor(() =>
      $('#rf-vip-code')?.value === String(arch.id) && /в архиве/.test($('#rf-vip-code').selectedOptions[0]?.textContent || '')));
    click($('[data-close]'));
    MODS.forms.openReservationForm(row?.id);
    check('другой брони архивный код не предлагается', await waitFor(() => !!$('#rf-vip-code'))
      && ![...$('#rf-vip-code').options].some(o => o.value === String(arch.id)));
    click($('[data-close]'));
    // главный заменён на гостя с архивным кодом профиля (демо: у Гусева — «03») — код подставлен с пометкой
    const c03 = (await apiJson('GET', '/api/stays/fund')).body.vip_codes.find(c => c.code === '03');
    await apiJson('PUT', `/api/stays/vip-codes/${c03?.id}/archive`, { archived: true });
    await (MODS.stays.staysFund(true));
    MODS.forms.openReservationForm();
    await waitFor(() => !!$('#rf-guest-q'));
    input($('#rf-guest-q'), 'Орлов');
    await waitFor(() => !!$(pick));
    click($(pick));
    await waitFor(() => $('#rf-vip-code').value === String(c13?.id));
    click($('[data-occ-del="0"]'));
    input($('#rf-guest-q'), 'Гусев');
    const pick03 = `[data-pick-guest][data-code="${c03?.id}"]`;
    await waitFor(() => !!$(pick03));
    click($(pick03));
    check('главный с архивным кодом профиля — код подставлен с пометкой «в архиве»', await waitFor(() =>
      $('#rf-vip-code').value === String(c03?.id) && /в архиве/.test($('#rf-vip-code').selectedOptions[0]?.textContent || '')),
    $('#rf-vip-code').value);
    input($('#rf-number'), 'EG' + uniq);
    change($('#rf-check-in'), d1);
    await waitFor(() => [...$('#rf-category').options].some(o => o.value === String(cat.id)));
    change($('#rf-category'), String(cat.id));
    change($('#rf-check-out'), d2);
    click($('[data-save]'));
    const g03 = (await pollApi(`/api/stays/bookings?first=${d1}&last=${d1}&category_ids=${cat.id}&q=EG${uniq}`,
      b => b?.rows?.length > 0)).rows?.[0];
    check('сохранено: архивный код профиля главного («03») стоит в брони', g03?.vip_code === '03', JSON.stringify(g03));
    await waitFor(() => !$('#rf-vip-code'));
    await apiJson('PUT', `/api/stays/vip-codes/${c03?.id}/archive`, { archived: false });
    await (MODS.stays.staysFund(true));
  }
  
  const DEMO_SURNAMES = ['Лебедев', 'Фомина', 'Зайцев', 'Гусев', 'Кузьмин', 'Белова'];
  
  async function roleSmoke() {
    console.log(`\nСмоук под логином ${LOGIN}`);
    const me = (await apiJson('GET', '/api/auth/me')).body;
    const menu = me.menu.map(m => m.id);
    if (menu.includes('stays')) {
      window.navigate('stays');
      await waitFor(() => $$('#view-stays [data-stab]').length > 0);
      for (const b of $$('#view-stays [data-stab]').map(x => x.dataset.stab)) {
        click($(`[data-stab="${b}"]`));
        const ok = await waitFor(() => staysReady('stays-body') && text('#stays-body').length > 0);
        check(`вкладка «${b}» отрисована`, ok);
        if (me.permissions.includes('stays.occupancy') && !me.permissions.includes('stays.view')) {
          const leaked = DEMO_SURNAMES.filter(s => text('#view-stays').includes(s));
          check(`вкладка «${b}»: без фамилий гостей`, !leaked.length, leaked.join(', '));
        }
      }
      const names = me.permissions.includes('stays.view');
      check(names ? 'вкладка «Брони» есть (с фамилиями)' : 'вкладки «Брони» нет (занятость)',
        !!$('#view-stays [data-stab="bookings"]') === names);
      const full = me.permissions.includes('stays.guests');
      const create = me.permissions.includes('stays.edit');
      const mineEdit = me.permissions.includes('stays.mine_guest_edit');
      check('вкладки «Гости» в шахматке больше нет', !$('#view-stays [data-stab="guests"]'));
      check(full || create || mineEdit ? 'раздел «Гости» есть в меню (справочник или создание)'
                             : 'раздела «Гости» нет в меню',
        window.state.menu.some(m => m.id === 'guests') === (full || create || mineEdit));
      if (me.permissions.includes('stays.view') || me.permissions.includes('stays.occupancy')) {
        for (const [tab, newBtn] of [['blocks', '#bl-new'], ['ooo', '#oo-new']]) {
          check(`вкладка «${tab}» есть для всех уровней`, !!$(`#view-stays [data-stab="${tab}"]`));
          click($(`#view-stays [data-stab="${tab}"]`));
          await waitFor(() => staysReady('stays-body') && text('#stays-body').length > 0);
          check(`вкладка «${tab}»: кнопка создания только с stays.edit`, !!$(newBtn) === me.permissions.includes('stays.edit'));
        }
      }
      if (!names) {
        click($('#view-stays [data-stab="units"]'));
        await waitFor(() => staysReady('stays-body') && text('#stays-body').length > 0);
        check('занятость: нет ◆ и VIP-кода', !/◆/.test($('#view-stays').textContent) && !$('#view-stays [data-vip-code]')
          && !$('#sf-special') && !$('[data-sf-dd="vipcode"]'));
      }
      check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
      if (names && !me.permissions.includes('stays.edit')) await familyReadOnly();
    }
    if (menu.includes('mystays')) {
      window.navigate('mystays');
      check('«Мои гости» отрисованы', await waitFor(() => !!$('#mine-body') && staysReady('mine-body')));
      for (const tab of ['month', 'guests', 'today']) {
        click($(`#view-mystays [data-mtab="${tab}"]`));
        check(`«Мои гости»: вкладка «${tab}» отрисована`, await waitFor(() => $(`#view-mystays [data-mtab="${tab}"]`)?.classList.contains('btn-primary')
          && !!$('#mine-body') && staysReady('mine-body')));
      }
      check('«Мои гости»: нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-mystays').innerHTML));
    }
  }
  
  /* Батлер на шахматке и табло (часть 4 §6): уровень «с фамилиями», только чтение, своя бронь в рамке,
     подбор кандидатов виден без кнопок назначения */
  async function butlerBoard() {
    console.log('\nБатлер · шахматка и табло только для чтения');
    const mine = (await apiJson('GET', '/api/stays/mine/today')).body;
    const own = (mine.reservations || [])[0];
    check('у батлера есть своя бронь (демо)', !!own);
    if (!own) return;
    const first = (own.check_in || own.first || serverToday()).slice(0, 10);
    const probe = (await apiJson('GET', `/api/stays/board/units?first=${first}&last=${first}`)).body;
    const bar = (probe.bars || []).find(b => b.mine);
    check('сервер помечает свою полосу', !!bar, JSON.stringify(own));
    window.navigate('stays');
    await openMonth(first.slice(0, 8) + '01');
    check('шахматка открылась', await waitFor(() => !!$('#view-stays [data-unit-row]')));
    check('своя полоса с рамкой', !!$('#view-stays .sb-bar.sb-mine'));
    check('рамка только у своих', $$('#view-stays .sb-bar.sb-mine').length === new Set($$('#view-stays .sb-bar.sb-mine').map(e => e.dataset.bar)).size);
    check('нет кнопки «+ Бронь»', !$('#sb-new'));
    const row = $('#view-stays [data-unit-row] .sb-unit');
    if (row) click(row);
    check('клик по объекту не открывает форму OOO', !(await waitFor(() => !!$('#hf-unit'), 600)));
    const mineBar = $('#view-stays .sb-bar.sb-mine');
    if (mineBar) {
      click(mineBar);
      check('своя бронь: карточка открылась', await waitFor(() => !!$('#modal .sb-history') || !!$('#modal [data-close]')));
      check('в карточке нет кнопок назначения, статуса и группы', !$('#rc-assign') && !$('#rc-status') && !$('#rc-group'));
      check('своя бронь: «Изменить» (stays.mine_res_edit)', !!$('#rc-edit'));
      click($('#modal [data-close]'));
    }
    for (const tab of ['ooo', 'blocks']) {
      click($(`#view-stays [data-stab="${tab}"]`));
      await waitFor(() => staysReady('stays-body') && text('#stays-body').length > 0);
      check(`вкладка «${tab}»: без кнопки создания`, !$('#oo-new') && !$('#bl-new'));
    }
    click($('#view-stays [data-stab="day"]'));
    check('табло дня открылось', await waitFor(() => !!$('#db-date')));
    change($('#db-date'), first);
    await waitFor(() => $('#db-date')?.value === first && !!$('[data-dtab="in_house"]'));
    click($('[data-dtab="in_house"]'));
    await waitFor(() => staysReady('stays-body'));
    check('табло: проживающие видны', text('#stays-body').length > 0 && staysReady('stays-body'));
    check('табло: нет кнопок назначения и подмены', !$('[data-replace-res]') && !$('#bb-assign') && !$('[data-pick]'));
    const cand = await apiJson('GET', `/api/stays/coverage/candidates?day=${first}&reservation_id=${own.reservation_id}`);
    check('подбор кандидатов читается', cand.status === 200, String(cand.status));
    const put = await apiJson('PUT', '/api/stays/coverage/day', { day: first, reservation_id: own.reservation_id, employee_id: 1 });
    check('назначение — 403', put.status === 403, String(put.status));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  /* Батлер правит своего гостя (часть 4 §3): из карточки своей брони — карточка гостя, «+ ребёнок» с новым
     человеком (становится «своим» — его профиль открывается), пожелание к объекту через предпросмотр */
  async function butlerEdits() {
    console.log('\nБатлер · семья и пожелания своего гостя');
    const own = ((await apiJson('GET', '/api/stays/mine/today')).body.reservations || [])[0];
    if (!own) { check('у батлера есть своя бронь (демо)', false); return; }
    const gid = own.guests.find(g => g.role === 'main')?.guest_id ?? own.guests[0]?.guest_id;
    window.navigate('stays');
    await waitFor(() => $$('#view-stays [data-stab]').length > 0);
    MODS.stays.openReservationCard(own.reservation_id);
    check('своя бронь: кнопка «Карточка» гостя', await waitFor(() => !!$(`#modal [data-guest-card="${gid}"]`)));
    click($(`#modal [data-guest-card="${gid}"]`));
    check('карточка своего гостя открылась', await waitFor(() => !!$('#drawer [data-gc-family-open]')), text('#drawer'));
    const editFamily = $('#drawer [data-gc-family-edit]');
    check('батлер: «Изменить профиль», редактор дерева и «Предпочитает»', !!$('#gc-edit')
      && !!editFamily && !!$('#gc-prefs [data-pref-add]'));

    const last = 'Батлеров' + uniq;
    click(editFamily);
    await waitFor(() => !!$('#modal [data-ft-add="child"]'));
    click($('#modal [data-ft-add="child"]'));
    check('панель «Добавить ребёнка»', await waitFor(() => !!$('#modal [data-ft-child-mode="new"]')));
    click($('#modal [data-ft-child-mode="new"]'));
    input($('#modal [data-ft-last]'), last);
    input($('#modal [data-ft-first]'), 'Сын');
    change($('#modal [data-ft-gender]'), 'm');
    click($('#modal [data-ft-create]'));
    check('новый ребёнок в дереве', await waitFor(() => text('#modal .ft-tree').includes(last)), text('#modal'));
    click($('#modal [data-close]'));
    const child = (await apiJson('GET', `/api/stays/guests/${gid}/family`)).body.people.find(p => p.name.includes(last));
    check('ребёнок записан на сервере', !!child);
    if (!child) return;
    const pick = (await apiJson('GET', `/api/stays/guests?q=${encodeURIComponent(last)}&mine=1`)).body;
    check('поиск для связи у батлера — свои гости (новый ребёнок среди них)', pick.some(x => x.id === child.id));
    for (const sur of DEMO_SURNAMES.slice(0, 3)) {
      const ids = (await apiJson('GET', `/api/stays/guests?q=${encodeURIComponent(sur)}&mine=1`)).body.map(x => x.id);
      const open = await Promise.all(ids.map(id => apiJson('GET', `/api/stays/guests/${id}`).then(r => r.status)));
      check(`поиск «${sur}» среди своих — только свои`, open.every(st => st === 200), JSON.stringify(open));
    }
    /* карточка — боковая панель: openGuestCard перерисует её сам, закрывать не нужно.
       Ждём отрисовки: на грязной базе (прогон после admin'а) API медленный, и поздний
       рендер ребёнка затёр бы панель перед следующим шагом */
    await MODS.forms.openGuestCard(child.id);
    check('профиль нового человека открывается батлеру (свой)', await waitFor(() => text('#drawer').includes(last) && !!$('#gc-edit')),
      text('#drawer'));
    click($('#drawer [data-close]'));
    await sleep(200);
  
    /* пожелание «объект» своему гостю — другой объект той же категории: сначала предпросмотр */
    const res = (await apiJson('GET', `/api/stays/reservations/${own.reservation_id}`)).body;
    await MODS.forms.openGuestCard(gid);
    await waitFor(() => !!$('#gc-prefs [data-pref-kind]'));
    const fund = await MODS.stays.staysFund();
    const now = new Set(res.segments.map(sg => sg.unit_id));
    const target = fund.units.find(u => u.category_id === res.category_id && !now.has(u.id)) || fund.units.find(u => !now.has(u.id));
    check('есть объект для пожелания', !!target);
    if (!target) return;
    const was = (await apiJson('GET', `/api/stays/guests/${gid}/prefs`)).body.length;
    change($('#gc-prefs [data-pref-kind]'), 'unit');
    /* фонд карточки мог быть взят из кэша до паблиша фонда сценарием: ждём, пока список
       объектов обновится, и проверяем, что выбор встал — иначе add молча ничего не сделает */
    await waitFor(() => { const sel = $('#gc-prefs [data-pref-ref]');
      return sel && [...sel.options].some(o => o.value === String(target.id)); }, 15000);
    const refSel = $('#gc-prefs [data-pref-ref]');
    change(refSel, String(target.id));
    check('объект выбран в списке', refSel.value === String(target.id));
    click($('#gc-prefs [data-pref-add]'));
    const row = () => [...$$('#gc-prefs [data-pref-row]')].some(r => r.textContent.includes(target.label));
    /* около полуночи фоновый night_sync держит блокировки — preview ждёт их дольше обычного */
    await waitFor(() => !!$('#gc-prefs [data-pref-apply]') || row(), 30000);
    if ($('#gc-prefs [data-pref-apply]')) {
      check('предпросмотр «что изменится» показан', text('#gc-pref-out').length > 0, text('#gc-prefs'));
      check('предпросмотр ничего не сохранил', (await apiJson('GET', `/api/stays/guests/${gid}/prefs`)).body.length === was);
      if ($('#gc-prefs [data-pref-apply]').disabled) {
        check('овербукинг без права — «Применить» заперта', /овербук|без объекта/i.test(text('#gc-prefs')), text('#gc-prefs'));
        click($('#gc-prefs [data-pref-cancel]'));
      } else {
        click($('#gc-prefs [data-pref-apply]'));
        check('пожелание применено после предпросмотра', await waitFor(row), text('#gc-prefs'));
      }
    } else {
      check('пожелание без переездов сохранено сразу', row(), text('#gc-prefs'));
    }
    const saved = (await apiJson('GET', `/api/stays/guests/${gid}/prefs`)).body;
    check('пожелания на сервере совпадают с карточкой', saved.length === $$('#gc-prefs [data-pref-row]').length, JSON.stringify(saved));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#modal').innerHTML));
    click($('#modal [data-close]'));
    click($('#drawer .x'));
    await sleep(200);
  }
  
  /* Экран «Мои гости» у батлера (часть 4 §5): три вкладки на данных, которые заводит администратор —
     бронь без объекта (овербукинг), предварительная бронь и гость, которого ведут двое */
  async function butlerMine() {
    console.log('\nБатлер · «Мои гости»: сегодня, мой месяц, все мои гости');
    const today = serverToday();
    const tomorrow = addDays(today, 1);
    check('вход админом для подготовки данных', await relogin('admin'));
    const fund = (await apiJson('GET', '/api/stays/fund')).body;
    const ivanov = fund.escorts.find(e => e.name.startsWith('Иванов'));
    const colleague = fund.escorts.find(e => !e.name.startsWith('Иванов'));
    check('Иванов и коллега в «Сопровождают гостей»', !!ivanov && !!colleague);
    const one = await fundCategory('MN' + uniq, ['MN' + uniq + '-1']);
    const two = await fundCategory('TN' + uniq, ['TN' + uniq + '-1']);
    const guest = async (last, extra = {}) => (await apiJson('POST', '/api/stays/guests', { last_name: last + uniq, ...extra })).body;
    const book = async (number, cat, ci, co, g, extra = {}) => (await apiJson('POST', '/api/stays/reservations', { number: number + uniq,
      check_in: ci, check_out: co, category_id: cat.id, occupants: [{ guest_id: g.id, role: 'main', date_from: ci, date_to: co }], ...extra })).body.result;
    const cover = (day, rid, emp) => apiJson('PUT', '/api/stays/coverage/day', { day, reservation_id: rid, employee_id: emp });
    const gTaken = await guest('Занятой');
    const gOver = await guest('Овербукнутый', { special: true, birth_date: '1980-01-01' });
    const gTent = await guest('Предварительный');
    const gForeign = await guest('Чужой');
    await book('MA', one.cat, today, addDays(today, 4), gTaken);                               // занимает единственный объект
    const over = await book('MB', one.cat, today, addDays(today, 4), gOver);                    // бронь без объекта
    const tent = await book('MT', two.cat, today, addDays(today, 3), gTent, { status: 'tentative',
      logistics: [{ kind: 'transfer', date: today, time: '07:40', description: 'встреча ' + uniq },
        { kind: 'transfer', date: tomorrow, time: '10:00', description: 'проводы ' + uniq }] });
    const foreign = await book('MF', two.cat, addDays(today, 5), addDays(today, 6), gForeign);
    check('овербукинг: бронь без объекта', over?.segments?.[0]?.unit_id == null, JSON.stringify(over?.segments));
    check('предварительная бронь создана', tent?.status === 'tentative', String(tent?.status));
    await cover(today, over.id, ivanov.employee_id);
    await cover(tomorrow, over.id, colleague.employee_id);          // вторую ночь гостя ведёт коллега
    await cover(today, tent.id, ivanov.employee_id);
    await cover(today, foreign.id, colleague.employee_id);
    check('вход батлером обратно', await relogin(LOGIN));
  
    const todayApi = (await apiJson('GET', '/api/stays/mine/today')).body;
    check('API: «без объекта» и предварительная — в «Сегодня»', [over.id, tent.id].every(id => todayApi.reservations.some(r => r.reservation_id === id)));
  
    /* «Сегодня» */
    MODS.mine.mineState.tab = 'today';
    window.navigate('mystays');
    check('«Сегодня»: карточки', await waitFor(() => !!$(`[data-mine-card="${over.id}"]`)));
    const card = text(`[data-mine-card="${over.id}"]`);
    check('«Сегодня»: ◆, объект «без объекта», заезд–выезд', /◆/.test(card) && /без объекта/.test(card) && card.includes(dateRu(today)), card);
    const tcard = text(`[data-mine-card="${tent.id}"]`);
    check('«Сегодня»: предварительная и логистика сегодня/завтра', /предварительная/.test(tcard) && /сегодня/.test(tcard) && tcard.includes('встреча ' + uniq)
      && /завтра/.test(tcard) && tcard.includes('проводы ' + uniq), tcard);
    check('«Сегодня»: основное действие открывает бронь', !!$(`[data-mine-open="${over.id}"]`));
    check('«Сегодня»: правка доступна из карточки брони', !$(`[data-mine-res="${over.id}"]`));
    check('«Сегодня»: чужой брони нет', !$(`[data-mine-card="${foreign.id}"]`));
    const openBooking = $(`[data-mine-open="${over.id}"]`);
    openBooking?.focus();
    click(openBooking);
    check('в карточке «Изменить» по правам', await waitFor(() => $('#modal-title')?.textContent.includes('Бронь'))
      && !!$('#rc-edit') === me_can('stays.mine_res_edit'));
    click($('#rc-edit'));
    check('«Сегодня» → «Открыть бронь» → «Изменить»: даты заперты', await waitFor(() => $('#rf-check-in')?.disabled === true));
    input($('#rf-note'), 'дописал батлер ' + uniq);
    click($('[data-save]'));
    const saved = await pollApi(`/api/stays/reservations/${over.id}`, r => r.note === 'дописал батлер ' + uniq);
    check('«Сегодня»: примечание сохранено', saved.note === 'дописал батлер ' + uniq);
    check('после сохранения экран открыт, примечание на карточке', await waitFor(() => !$('#rf-check-in')
      && text(`[data-mine-card="${over.id}"]`).includes('дописал батлер ' + uniq)), text(`[data-mine-card="${over.id}"]`));
    check('после записи фокус на той же брони', await waitFor(() => document.activeElement?.dataset.mineOpen === String(over.id)));
  
    /* «Мой месяц» */
    click($('[data-mtab="month"]'));
    check('«Мой месяц»: сетка', await waitFor(() => !!$('#view-mystays .mm-grid [data-mine-load]')));
    check('«Мой месяц»: полоса нагрузки — цвет по уровню', !!$(`[data-mine-load] [data-day="${today}"][data-load-level]`));
    check('«Мой месяц»: строка «без объекта» с красной полосой', !!$(`[data-mine-row="none"] .mm-bar.mm-none[data-bar="${over.id}"]`)
      && /без объекта/.test(text('[data-mine-row="none"]')));
    check('«Мой месяц»: предварительная — бледная пунктирная полоса', !!$(`.mm-bar.tentative[data-bar="${tent.id}"]`));
    check('«Мой месяц»: чужой брони нет', !$(`.mm-bar[data-bar="${foreign.id}"]`));
    const bar = $(`.mm-bar[data-bar="${tent.id}"]`);
    const want = (Number(today.slice(8)) - 0.5) * 100 / monthDays();
    check('полоса по половинкам суток: заезд с середины дня', Math.abs(parseFloat(bar.style.left) - want) < 0.01, `${bar.style.left} ≠ ${want}`);
    click(bar);
    check('«Мой месяц»: клик по полосе — карточка брони', await waitFor(() => /Бронь /.test(text('#modal'))), text('#modal'));
    click($('#modal [data-close]'));
    /* ◀ ▶ меняют и месяц экрана, и общий месяц приложения */
    const was = ([MODS.core.state.year, MODS.core.state.month]);
    const label = text('#sm-label');
    click($('#sm-next'));
    check('◀ ▶: месяц сменился и в приложении', await waitFor(() => text('#sm-label') !== label
      && (MODS.core.state.year * 12 + MODS.core.state.month) === was[0] * 12 + was[1] + 1));
    check('◀ ▶: в следующем месяце сетка отрисована', await waitFor(() => !!$('.mm-grid [data-mine-load]')));
    click($('#sm-prev'));
    check('◀: вернулись', await waitFor(() => text('#sm-label') === label && !!$(`[data-mine-row="none"]`)));
  
    /* 375 px: страница не шире окна, сетка месяца прокручивается внутри себя */
    const css = await (await fetch('/static/css/app.css')).text();
    check('375 px: сетка месяца прокручивается внутри себя (.sb-grid overflow:auto)', /\.sb-grid\s*\{[^}]*overflow:\s*auto/.test(css));
        /* миграция с jsdom: там окно было 375 px, на Playwright — 1280: сравнение с магической
       375 ловило лишь саму ширину окна. Намерение проверки — «страница не переполнена
       горизонтально» — выражается сравнением с фактическим вьюпортом, на любом. */
    check('страница без горизонтального переполнения (scrollWidth ≤ viewport)',
      window.document.documentElement.scrollWidth <= window.innerWidth);
    check('375 px: широкая сетка только внутри .mm-grid', $$('#view-mystays .sb-track').every(t => t.closest('.mm-grid')));
    check('«Мой месяц»: нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-mystays').innerHTML));
  
    /* «Все мои гости» */
    click($('[data-mtab="guests"]'));
    check('«Все мои гости»: список', await waitFor(() => !!$('#mg-q') && !!$('[data-mine-grow]')));
    input($('#mg-q'), 'Овербукнутый' + uniq);
    check('поиск находит своего', await waitFor(() => $$('[data-mine-grow]').length === 1 && /Овербукнутый/.test(text('#mg-result'))), text('#mg-result'));
    input($('#mg-q'), 'Чужой' + uniq);
    check('поиск не находит чужого', await waitFor(() => !$('[data-mine-grow]') && /нет/.test(text('#mg-result'))), text('#mg-result'));
    input($('#mg-q'), 'Овербукнутый' + uniq);
    await waitFor(() => $$('[data-mine-grow]').length === 1);
    click($('[data-mine-grow]'));
    check('карточка гостя с историей', await waitFor(() => !!$('#mg-history [data-mine-hist]')), text('#modal'));
    const hist = text('#mg-history');
    const ddmm = iso => dateRu(iso).slice(0, 5);
    check('история: «вёл я» с датами как есть', hist.includes(`вёл я ${ddmm(today)}–${ddmm(tomorrow)}`), hist);
    check('история: имя другого батлера', hist.includes(`вёл(а) ${colleague.name.split(' ')[0]}`), hist);
    check('карточка гостя: «Изменить профиль» по правам', !!$('#mg-edit') === me_can('stays.mine_guest_edit'));
    click($('#mg-edit'));
    check('профиль открывается на правку', await waitFor(() => !!$('#gf-note') || !!$('[data-save]')), text('#modal'));
    const note = $('#gf-note') || $('#modal textarea');
    input(note, 'заметка батлера ' + uniq);
    click($('[data-save]'));
    const gsaved = await pollApi(`/api/stays/guests/${gOver.id}`, g => g.note === 'заметка батлера ' + uniq);
    check('правка профиля из карточки сохранена', gsaved.note === 'заметка батлера ' + uniq);
    check('карточка переоткрылась с новой заметкой', await waitFor(() => text('#modal [data-mine-note]').includes('заметка батлера ' + uniq)), text('#modal'));
    click($('#modal [data-close]'));
    check('«Все мои гости»: нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-mystays').innerHTML));
  }
  const dateRu = iso => iso.split('-').reverse().join('.');
  const me_can = perm => (MODS.app.can(perm));
  const monthDays = () => new Date(Date.UTC(...([MODS.core.state.year, MODS.core.state.month]), 0)).getUTCDate();
  
  async function moreForms() {
    console.log('\n5 · Блоки, совместное проживание, гость, поля');
    /* все даты шага — в одном месяце (следующем): day(9) — 1-е число */
    const next = addDays(serverToday().slice(0, 8) + '01', 40).slice(0, 8) + '01';
    const day = n => addDays(next, n - 9);
    const code = 'FM' + uniq;
    const { cat, units: [u1, u2] } = await fundCategory(code, [code + '-1', code + '-2']);
    const rField = 'trip' + uniq.toLowerCase(), gField = 'pet' + uniq.toLowerCase();
    await apiJson('POST', '/api/stays/fields', { target: 'reservation', code: rField, title: 'Откуда', kind: 'text' });
    await apiJson('POST', '/api/stays/fields', { target: 'guest', code: gField, title: 'Питомец', kind: 'text' });
    const g = (await apiJson('POST', '/api/stays/guests', { last_name: 'Формин' + uniq })).body;
    const g2 = (await apiJson('POST', '/api/stays/guests', { last_name: 'Связанов' + uniq })).body;
    const ra = (await apiJson('POST', '/api/stays/reservations', { number: 'FA' + uniq, check_in: day(10), check_out: day(13),
      category_id: cat.id, occupants: [{ guest_id: g.id, role: 'main', date_from: day(10), date_to: day(13) }] })).body.result;
    const rb = (await apiJson('POST', '/api/stays/reservations', { number: 'FB' + uniq, check_in: day(10), check_out: day(13),
      category_id: cat.id })).body.result;
  
    window.navigate('stays');
    await openMonth(day(9));
    await resetFilters();
    await setCheck(`[data-sf-cat="${cat.id}"]`, true);
    check('объекты категории на шахматке', await waitFor(() => !!$(`[data-unit-row="${u2.id}"]`)));
  
    /* блок / OOO: клик по объекту → форма с предпросмотром */
    click($(`[data-unit-row="${u2.id}"] .sb-unit`));
    check('форма OOO открылась', await waitFor(() => !!$('#hf-start')));
    check('OOO: галочки «с утра» и «до вечера»', !!$('#hf-start-am') && !!$('#hf-end-pm'));
    change($('#hf-start'), day(14)); change($('#hf-end'), day(15)); input($('#hf-title'), 'Ремонт');
    click($('#rf-preview'));
    check('предпросмотр блока', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))));
    click($('[data-save]'));
    check('OOO на шахматке', await waitFor(() => !!$(`[data-unit-row="${u2.id}"] [data-hold]`)));
    click($(`[data-unit-row="${u2.id}"] [data-hold]`));
    check('правка блока: название подставлено', await waitFor(() => $('#hf-title')?.value === 'Ремонт'));
    click($('#hf-delete'));
    check('удаление блока — с предпросмотром', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))));
    click($('[data-save]'));
    check('блок удалён', await waitFor(() => !$(`[data-unit-row="${u2.id}"] [data-hold]`)));
  
    /* совместное проживание из карточки брони */
    await waitFor(() => !!$(`#view-stays [data-bar="${ra.id}"]`));
    click($(`#view-stays [data-bar="${ra.id}"]`));
    check('кнопка «Совместное проживание»', await waitFor(() => !!$('#rc-group')));
    click($('#rc-group'));
    check('подходящая бронь в списке', await waitFor(() => !!$(`[data-cohabit="${rb.id}"]`)));
    $(`[data-cohabit="${rb.id}"]`).checked = true;
    click($('#rf-preview'));
    check('предпросмотр совместного проживания', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))));
    click($('[data-save]'));
    const da = await pollApi(`/api/stays/reservations/${ra.id}`, b => !!b.group_id);
    const db_ = (await apiJson('GET', `/api/stays/reservations/${rb.id}`)).body;
    check('брони в одной группе и одном объекте', da.group_id && da.group_id === db_.group_id
      && da.segments[0].unit_id === db_.segments[0].unit_id);
  
    /* сопровождающие и настраиваемые поля брони */
    click($(`#view-stays [data-bar="${ra.id}"]`));
    await waitFor(() => !!$('#rc-edit'));
    click($('#rc-edit'));
    check('форма брони: поле «Откуда»', await waitFor(() => !!$(`[data-rf-field="${rField}"]`)));
    input($(`[data-rf-field="${rField}"]`), 'Москва');
    click($('#rf-comp-add'));
    await waitFor(() => !!$('[data-cp-desc="0"]'));
    change($('[data-cp-kind="0"]'), 'security'); change($('[data-cp-desc="0"]'), 'Охрана 2 чел.');
    click($('[data-save]'));
    const da2 = await pollApi(`/api/stays/reservations/${ra.id}`, b => b.fields?.[rField] === 'Москва' && b.companions?.length > 0);
    check('поле брони сохранено', da2.fields[rField] === 'Москва', JSON.stringify(da2.fields));
    check('сопровождающий сохранён', da2.companions.some(c => c.kind === 'security' && c.description === 'Охрана 2 чел.'));
  
    /* Дождаться сохранения в интерфейсе и открыть свежую сетку: текущая полоса
       может быть видна ещё до завершения запроса обновления после записи. */
    check('форма брони закрылась после сохранения', await waitFor(() => $('#modal-backdrop').classList.contains('hidden')));
    check('сетка с сохранённой бронью загружена', await openMonth(day(9)));
    /* карточка гостя: история, связи, особые даты, поле */
    click($(`#view-stays [data-bar="${ra.id}"]`));
    await waitFor(() => !!$(`[data-guest-card="${g.id}"]`));
    click($(`[data-guest-card="${g.id}"]`));
    check('карточка гостя: история проживаний', await waitFor(() => text('#gc-history').includes('FA' + uniq)));
    check('карточка гостя из брони: можно открыть семейное дерево', !!$('#drawer [data-gc-family-open]'));
    input($('#gc-link-q'), 'Связанов' + uniq);
    check('поиск гостя для связи', await waitFor(() => !!$(`[data-link-pick="${g2.id}"]`)));
    click($(`[data-link-pick="${g2.id}"]`));
    check('семейных видов нет в «Прочих связях» — семья правится в дереве',
      !$$('#gc-link-kind option').some(o => ['spouse', 'spouse_former', 'parent'].includes(o.value)));
    change($('#gc-link-kind'), 'colleague');
    click($('#gc-link-add'));
    check('связь «коллега» в карточке', await waitFor(() => text('#gc-links').includes('Связанов' + uniq)
      && text('#gc-links').includes('коллега')));
    click($('#gc-edit'));
    check('форма гостя: особые даты', await waitFor(() => !!$('#gf-sd-add')));
    click($('#gf-sd-add'));
    await waitFor(() => !!$('[data-sd-what="0"]'));
    change($('[data-sd-date="0"]'), day(30)); change($('[data-sd-what="0"]'), 'юбилей');
    input($(`[data-gf-field="${gField}"]`), 'кот');
    click($('[data-save]'));
    const gc = await pollApi(`/api/stays/guests/${g.id}`, b => b.fields?.[gField] === 'кот');
    check('особая дата сохранена', gc.special_dates.some(x => x.what === 'юбилей' && x.date === day(30)), JSON.stringify(gc.special_dates));
    check('поле гостя сохранено', gc.fields[gField] === 'кот');
    check('связь видна в профиле', gc.links.some(l => l.guest_id === g2.id && l.label === 'коллега'));
    click($('#drawer [data-close]'));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML + ($('#modal')?.innerHTML || '')));
    void u1;
  }
  
  /* 8 · вкладка «Брони»: 205 односуточных броней в далёком окне (больше одной страницы в 200) */
  async function bookingsTab() {
    console.log('\n8 · Вкладка «Брони»');
    const day = n => addDays(serverToday(), n);
    const code = 'BK' + uniq;
    const { cat } = await fundCategory(code, [code + '-1']);
    const evil = `<i id="bk-xss">Зло${uniq}</i>`;
    const g = (await apiJson('POST', '/api/stays/guests', { last_name: evil })).body;
    const N = 205;
    const made = [];
    for (let i = 0; i < N; i += 10) {
      const batch = await Promise.all(Array.from({ length: Math.min(10, N - i) }, (_, k) => {
        const n = i + k;
        return apiJson('POST', '/api/stays/reservations', { number: `BK${uniq}-${n}`, check_in: day(30 + n), check_out: day(31 + n),
          category_id: cat.id, occupants: n === 0 ? [{ guest_id: g.id, role: 'main', date_from: day(30), date_to: day(31) }] : [] });
      }));
      made.push(...batch);
    }
    check(`создано ${N} броней`, made.every(r => r.status === 200), JSON.stringify(made.find(r => r.status !== 200)?.body));
  
    MODS.stays.staysState.filters = MODS.stays.staysEmptyFilters(); Object.assign(MODS.bookings.staysBook, MODS.bookings.staysBookEmpty());
    window.navigate('stays');
    await waitFor(() => $$('#view-stays [data-stab]').length > 0);
    check('вкладка «Брони» есть', !!$('#view-stays [data-stab="bookings"]'));
    click($('#view-stays [data-stab="bookings"]'));
    check('вкладка «Брони» отрисована', await waitFor(() => !!$('#bk-total')));
    const rerendered = async (sel, act) => { act(); await idle(); return !!$(sel); };   // шаблоны lit не пересоздают элементы
    check('свой период', await rerendered('#bk-period', () => change($('#bk-period'), 'custom')) && !!$('#bk-first'));
    await rerendered('#bk-first', () => change($('#bk-first'), day(30)));
    check('конец периода ограничен 366 днями', $('#bk-last').max === day(30 + 365));
    await rerendered('#bk-last', () => change($('#bk-last'), day(240)));
    await rerendered('#bk-mode', () => change($('#bk-mode'), 'check_in'));
    /* Повтор сценария на том же сервере оставляет прежние записи. Выбираем только эту серию. */
    input($('#sf-q'), code);
    const ownTotal = () => Number(text('#bk-total').match(/Найдено броней: (\d+)/)?.[1]);
    check(`всего ${N} броней этой серии, показано 200`, await waitFor(() =>
      ownTotal() === N && $$('[data-bk-row]').length === 200), text('#bk-total'));
  
    const thOut = () => $('[data-bk-sort="check_out"]');
    await rerendered('#bk-total', () => click(thOut()));
    check('сортировка по выезду ↑', thOut().textContent.includes('↑'));
    await rerendered('#bk-total', () => click(thOut()));
    check('повторный клик — «Выезд ↓»', thOut().textContent.includes('↓'));
    const firstOut = $('[data-bk-row] td:nth-child(4)')?.textContent.trim();
    check('первой идёт самая поздняя бронь', firstOut === (MODS.core.dateRu(day(30 + N))), firstOut);
  
    click($('#bk-more'));
    check('«Показать ещё» добавляет строки', await waitFor(() => new Set($$('[data-bk-row]').map(row => row.dataset.bkRow)).size === N), String($$('[data-bk-row]').length));
    check('кнопки «Показать ещё» больше нет', !$('#bk-more'));
  
    check('гость в списке экранирован (текстом, не разметкой)', !$('#bk-xss') && text('#bk-result').includes('<i id="bk-xss">'));
    const resRow = $$('[data-bk-row]').find(tr => tr.textContent.includes(`BK${uniq}-0`));
    click(resRow);
    check('клик по строке открывает карточку', await waitFor(() => text('#modal').includes(`Бронь BK${uniq}-0`)), text('#modal'));
    check('в карточке гость показан текстом', !$('#bk-xss') && text('#modal').includes('Зло' + uniq));
    click($('#modal [data-close]'));
    await sleep(200);
  
    const exp = await proxy('GET', `/api/stays/bookings/export?first=${day(30)}&last=${day(240)}&mode=check_in`);
    check('выгрузка xlsx отдаётся', exp.status === 200 && String(exp.headers.get('content-type')).includes('spreadsheetml'), String(exp.status));
    check('кнопка «Выгрузить» у менеджера', !!$('#bk-xlsx'));
  
    /* период длиннее 366 дней: сообщение сервера видно пользователю */
    MODS.bookings.staysBook.first = day(0); MODS.bookings.staysBook.last = day(400); MODS.bookings.staysBook.custom = true;
    click($('#view-stays [data-stab="units"]'));
    await waitFor(() => !!$('.sb-grid'));
    click($('#view-stays [data-stab="bookings"]'));
    check('период больше 366 дней: объяснение', await waitFor(() => text('#stays-body').includes('не больше 366')), text('#stays-body'));
    Object.assign(MODS.bookings.staysBook, MODS.bookings.staysBookEmpty());
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  /* 9 · раздел «Гости»: справочник, поиск, «день рождения в ближайшие 30 дней», карточка, объединение */
  async function guestsTab() {
    console.log('\n9 · Раздел «Гости»');
    const today = serverToday();
    const soon = addDays(today, 10);
    const birth = `${Number(soon.slice(0, 4)) - 40}${soon.slice(4)}`.replace(/-02-29$/, '-02-28');
    const code = 'GS' + uniq;
    const { cat } = await fundCategory(code, [code + '-1']);
    const mk = body => apiJson('POST', '/api/stays/guests', body).then(r => r.body);
    const keep = await mk({ last_name: `Дублёв${uniq}`, first_name: 'Пётр', phone: '+7 916 400-11-22', birth_date: birth });
    const drop = await mk({ last_name: `Дублёв${uniq}`, first_name: 'Петя', preferences: { food: 'без лактозы' },
      special_dates: [{ date: '2020-06-01', what: 'годовщина' }] });
    const res = await apiJson('POST', '/api/stays/reservations', { number: `GS${uniq}`, check_in: addDays(today, 50),
      check_out: addDays(today, 52), category_id: cat.id, occupants: [{ guest_id: drop.id, role: 'main',
        date_from: addDays(today, 50), date_to: addDays(today, 52) }] });
    check('гости и бронь дубля созданы', !!keep.id && !!drop.id && res.status === 200, JSON.stringify(res.body));
  
    Object.assign(MODS.guests.staysGuests, MODS.guests.staysGuestsEmpty());
    window.navigate('guests');
    check('раздел «Гости» отрисован', await waitFor(() => !!$('#gl-total')));
    const rerendered = async (sel, act) => { act(); await idle(); return !!$(sel); };   // шаблоны lit обновляют элементы на месте
    /* посимвольный ввод с паузой дольше задержки поиска: поле не перерисовывается, фокус и текст на месте */
    const q = $('#gl-q');
    q.focus();
    const typed = `дублёв${uniq}`.toLowerCase();
    const firstTotal = $('#gl-total');
    for (const [i, ch] of [...typed].entries()) {
      q.value += ch;
      q.dispatchEvent(new window.Event('input', { bubbles: true }));
      await sleep(i === 3 ? 700 : 40);           // на 4-м символе поиск успевает уйти и вернуться
    }
    check('поиск по фамилии', await waitFor(() => $$('[data-gl-row]').length === 2),
      text('#gl-total'));
    check('при вводе поле поиска не теряет фокус и текст', $('#gl-q') === q && window.document.activeElement === q
      && q.value === typed, `${window.document.activeElement?.id} «${q.value}»`);
    check('телефон виден полному уровню', text('#gl-result').includes('+7 916 400-11-22'));
    await rerendered('#gl-total', () => input($('#gl-q'), `GS${uniq}`));
    check('поиск по номеру брони — гость брони', $$('[data-gl-row]').map(tr => Number(tr.dataset.glRow)).join() === String(drop.id));
    await rerendered('#gl-total', () => input($('#gl-q'), `дублёв${uniq}`));
    await rerendered('#gl-total', () => { $('#gl-birthday').checked = true; change($('#gl-birthday')); });
    check('фильтр «день рождения в ближайшие 30 дней»', $$('[data-gl-row]').map(tr => Number(tr.dataset.glRow)).join() === String(keep.id),
      text('#gl-total'));
    await rerendered('#gl-total', () => { $('#gl-birthday').checked = false; change($('#gl-birthday')); });
  
    click($(`[data-gl-row="${drop.id}"] td:nth-child(2)`));
    check('клик по строке открывает карточку гостя (боковая панель)', await waitFor(() => text('#drawer').includes('История проживаний')
      && text('#drawer').includes(`GS${uniq}`)), text('#drawer'));
    click($('#drawer [data-close]'));
    await sleep(200);
  
    for (const id of [keep.id, drop.id]) click($(`[data-gl-pick="${id}"]`));     // клик отмечает флажок
    check('«Объединить…» доступна для двух отмеченных', $('#gl-merge') && !$('#gl-merge').disabled);
    click($('#gl-merge'));
    check('окно объединения', await waitFor(() => !!$('#gm-preview')));
    click($('#gm-preview'));
    check('предпросмотр: что перенесётся', await waitFor(() => text('#gm-out').includes(`GS${uniq}`)
      && text('#gm-out').includes('food') && text('#gm-out').includes('годовщина')), text('#gm-out'));
    const still = (await apiJson('GET', `/api/stays/guests/${drop.id}`)).status;
    check('предпросмотр ничего не сохранил', still === 200, String(still));
    click($('#modal [data-save]'));
    check('после объединения в списке один гость', await waitFor(() => !$('#modal').innerHTML
      && $$('[data-gl-row]').length === 1 && !!$(`[data-gl-row="${keep.id}"]`)), text('#gl-total'));
    const card = (await apiJson('GET', `/api/stays/guests/${keep.id}/card`)).body;
    check('бронь и предпочтения перешли оставленному', card.stays.some(x => x.number === `GS${uniq}`)
      && card.preferences.food === 'без лактозы', JSON.stringify(card.stays));
    check('дубль удалён', (await apiJson('GET', `/api/stays/guests/${drop.id}`)).status === 404);
    /* как после перезагрузки страницы: состояние модуля с нуля, раздел рендерится заново с сервера */
    window.navigate('stays');
    await waitFor(() => !!$('.sb-grid'));
    Object.assign(MODS.guests.staysGuests, MODS.guests.staysGuestsEmpty());
    window.navigate('guests');
    await waitFor(() => !!$('#gl-q'));
    await rerendered('#gl-total', () => input($('#gl-q'), `дублёв${uniq}`));
    check('после перезагрузки в списке один гость', $$('[data-gl-row]').length === 1
      && !!$(`[data-gl-row="${keep.id}"]`), text('#gl-total'));
    click($(`[data-gl-row="${keep.id}"] td:nth-child(2)`));
    check('карточка после перезагрузки показывает перенесённое', await waitFor(() => text('#drawer').includes('История проживаний')
      && text('#drawer').includes(`GS${uniq}`) && text('#drawer').includes('без лактозы')), text('#drawer'));
    click($('#drawer [data-close]'));
    await sleep(200);
    Object.assign(MODS.guests.staysGuests, MODS.guests.staysGuestsEmpty());
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-guests').innerHTML));
  }
  
  /* 7в · Настройки → Сопровождение, ◆ и код на экранах, табло с причинами, фильтры (правила сопровождения §5, §6) */
  async function escortScreens() {
    console.log('\n7в · Сопровождение: справочник кодов, табло, ◆ и фильтры');
    const today = serverToday();
    const code = '5' + String(Date.now()).slice(-6), title = 'Тест ' + uniq;
    window.navigate('settings');
    await waitFor(() => !!$('#st-nav'));
    await go('stays_escort');
    check('экран: таблица кодов, коэффициент «Особого гостя», подсказка',
      !!$('#se-codes-table') && !!$('#se-special') && /подберите лимит нагрузки заново/.test(text('#st-body')));
    check('надбавок VIP/VVIP на экране нет', !$('#se-vip') && !$('#se-vvip') && !/VVIP/.test(text('#st-body')));
    check('сводка правил на дату', !!$('[data-rules-cats]') && !!$('[data-rules-groups]') && !!$('#se-to-fund'));
    click($('#se-code-add'));
    check('форма кода открылась', await waitFor(() => !!$('#vc-code')));
    input($('#vc-code'), code); input($('#vc-title'), title);
    $('#vc-escorted').checked = true; input($('#vc-factor'), '2');
    click($('[data-save]'));
    const created = (await pollApi('/api/stays/fund', b => b.vip_codes.some(c => c.code === code))).vip_codes.find(c => c.code === code);
    check('код заведён с сопровождением и коэффициентом', created?.escorted === true && created.factor === 2 && created.title === title,
      JSON.stringify(created));
    check('код в таблице', await waitFor(() => !!$(`[data-code-row="${created.id}"]`)));
  
    /* бронь в категории БЕЗ сопровождения: нужен батлер только по коду */
    const { cat } = await fundCategory('EC' + uniq, ['EC' + uniq + '-1', 'EC' + uniq + '-2'], undefined, false);
    const d1 = addDays(today, 20), d2 = addDays(today, 23);
    const sp = (await apiJson('POST', '/api/stays/guests', { last_name: 'Особый' + uniq, special: true, vip_code_id: created.id })).body;
    const plain = (await apiJson('POST', '/api/stays/guests', { last_name: 'Обычный' + uniq })).body;
    const book = (g, n) => apiJson('POST', '/api/stays/reservations', { number: n + uniq, check_in: d1, check_out: d2, category_id: cat.id,
      occupants: [{ guest_id: g.id, role: 'main', date_from: d1, date_to: d2 }] }).then(r => r.body.result);
    const rs = await book(sp, 'S'), rp = await book(plain, 'P');
    check('бронь копирует код профиля', rs.vip_code_id === created.id && rp.vip_code_id == null);
  
    window.navigate('stays');
    MODS.board.boardState.day = d1;
    await openMonth(d1, 'day');
    await resetFilters();
    const row = id => `#view-stays [data-db-row="${id}"]`;
    check('табло: обе брони', await waitFor(() => !!$(row(rs.id)) && !!$(row(rp.id))));
    check('табло: «не назначено» с причиной «код … — …»', /не назначено/.test(text(row(rs.id))) && text(`${row(rs.id)} [data-db-reasons]`).includes(`код ${code} — ${title}`),
      text(row(rs.id)));
    check('табло: бронь без правил — «не требуется»', /не требуется/.test(text(row(rp.id))), text(row(rp.id)));
    check('табло: ◆ у особого гостя и код рядом', !!$(`${row(rs.id)} .sb-star`) && text(`${row(rs.id)} [data-vip-code]`) === code);
    check('табло: без ◆ у обычного гостя', !$(`${row(rp.id)} .sb-star`));
    check('итоги: «Особых гостей», без VIP/VVIP', !!$('[data-db-special]') && !/VVIP/.test(text('.db-sum')), text('.db-sum'));
  
    /* фильтр «◆ Особый гость» и «VIP-код» */
    await setCheck('#sf-special', true);
    check('фильтр «◆ Особый гость»: обычный гость скрыт', await waitFor(() => !!$(row(rs.id)) && !$(row(rp.id))));
    await resetFilters();
    await setCheck(`[data-sf-vipcode="${created.id}"]`, true);
    check('фильтр «VIP-код»: только бронь с кодом', await waitFor(() => !!$(row(rs.id)) && !$(row(rp.id))));
    await resetFilters();
  
    /* шахматка объектов и «Брони»: ◆ и код */
    await openMonth(d1, 'units');
    check('полоса: ◆ и код', await waitFor(() => /◆/.test(text(`#view-stays [data-bar="${rs.id}"]`)) && text(`#view-stays [data-bar="${rs.id}"]`).includes(code)),
      text(`#view-stays [data-bar="${rs.id}"]`));
    check('полоса обычного гостя без ◆', !/◆/.test(text(`#view-stays [data-bar="${rp.id}"]`)));
    await setCheck('#sf-special', true);
    check('шахматка: фильтр «◆ Особый гость»', await waitFor(() => !!$(`#view-stays [data-bar="${rs.id}"]`) && !$(`#view-stays [data-bar="${rp.id}"]`)));
    await resetFilters();
    MODS.bookings.staysBook.custom = true; MODS.bookings.staysBook.first = d1; MODS.bookings.staysBook.last = d2;
    click($('#view-stays [data-stab="bookings"]'));
    check('«Брони»: ◆ и код', await waitFor(() => /◆/.test(text(`[data-bk-row="${rs.id}"]`)) && text(`[data-bk-row="${rs.id}"]`).includes(code)),
      text(`[data-bk-row="${rs.id}"]`));
    await setCheck('#sf-special', true);
    check('«Брони»: фильтр «◆ Особый гость»', await waitFor(() => !!$(`[data-bk-row="${rs.id}"]`) && !$(`[data-bk-row="${rp.id}"]`)));
    await resetFilters();
  
    /* сохранённый набор со старым полем vip: true переезжает в special */
    const legacy = (JSON.stringify(MODS.filters.staysCleanFilters({ vip: true })));
    check('набор со старым vip: true читается как special', JSON.parse(legacy).special === true && !('vip' in JSON.parse(legacy)));
  
    /* удаление использованного — 409 с текстом сервера; архив */
    window.navigate('settings');
    await waitFor(() => !!$('#st-nav'));
    await go('stays_escort');
    click($(`[data-code-del="${created.id}"]`));
    check('подтверждение удаления', await waitFor(() => !!$('[data-yes]')));
    click($('[data-yes]'));
    check('удаление использованного кода — сообщение 409', await waitFor(() => /Код используется/.test(text('#toast-host'))), text('#toast-host'));
    check('код остался', (await apiJson('GET', '/api/stays/fund')).body.vip_codes.some(c => c.id === created.id));
    click($(`[data-code-arch="${created.id}"]`));
    check('архив: в API', (await pollApi('/api/stays/fund', b => b.vip_codes.find(c => c.id === created.id)?.archived)).vip_codes
      .find(c => c.id === created.id).archived === true);
    check('архив: пометка в таблице', await waitFor(() => /в архиве/.test(text(`[data-code-row="${created.id}"]`))));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#st-body').innerHTML));
  
    /* дата до первой версии фонда: снимок 404 — «правила недоступны» только в блоке правил, остальной экран жив */
    const early = $('#se-date');
    early.value = '1990-01-01';
    early.dispatchEvent(new window.Event('change'));
    check('сопровождение: дата до фонда — сообщение в блоке правил',
      await waitFor(() => /правила на эту дату недоступны/.test(text('#st-body'))), text('#st-body').slice(0, 200));
    check('сопровождение: таблица кодов и список батлеров на месте', !!$('#se-codes-table') && !!$('[data-escort]')
      && !$('[data-rules-cats]'));
    const dateInput = $('#se-date');
    check('сопровождение: дата в поле сохранена', dateInput?.value === '1990-01-01');
    dateInput.value = serverToday();
    dateInput.dispatchEvent(new window.Event('change'));
    check('сопровождение: на нормальной дате правила вернулись', await waitFor(() => !!$('[data-rules-cats]')));
  }
  
  /* 9б · профиль гостя: «◆ Особый гость» и VIP-код; смена кода — галочка «обновить в бронях: N» и предпросмотр;
     вкладка «Гости» — фильтр «◆ Особые» и колонка кода (правила сопровождения §6) */
  async function guestProfileCode() {
    console.log('\n9б · Профиль гостя: особый гость и VIP-код');
    const today = serverToday();
    const codes = (await apiJson('GET', '/api/stays/fund')).body.vip_codes;
    const c13 = codes.find(c => c.code === '13'), c03 = codes.find(c => c.code === '03');
    const code = 'PC' + uniq;
    const { cat } = await fundCategory(code, [code + '-1', code + '-2']);
    const mk = body => apiJson('POST', '/api/stays/guests', body).then(r => r.body);
    const g = await mk({ last_name: `Профиль${uniq}А`, first_name: 'Антон', vip_code_id: c13.id });
    const plain = await mk({ last_name: `Профиль${uniq}Б`, first_name: 'Борис' });
    const book = n => apiJson('POST', '/api/stays/reservations', { number: `PC${n}${uniq}`, check_in: addDays(today, 60 + n * 5),
      check_out: addDays(today, 62 + n * 5), category_id: cat.id, occupants: [{ guest_id: g.id, role: 'main',
        date_from: addDays(today, 60 + n * 5), date_to: addDays(today, 62 + n * 5) }] }).then(r => r.body.result);
    const r1 = await book(0), r2 = await book(1);
    check('бронь копирует код профиля главного', r1.vip_code_id === c13.id && r2.vip_code_id === c13.id);
  
    window.navigate('stays');
    MODS.forms.openGuestForm(g.id);
    check('форма гостя: «◆ Особый гость» и «VIP-код»', await waitFor(() => !!$('#gf-special') && !!$('#gf-code')));
    check('нет прежнего выбора уровня', !$('#gf-level'));
    check('код профиля выбран, галочки обновления нет', $('#gf-code').value === String(c13.id) && $('#gf-upd-row').hidden);
    $('#gf-special').checked = true;
    change($('#gf-code'), String(c03.id));
    check('смена кода: галочка «обновить в бронях: 2»', await waitFor(() => !$('#gf-upd-row').hidden
      && text('#gf-upd-row').includes('обновить в бронях: 2') && $('#gf-upd').checked), text('#gf-upd-row'));
    click($('#rf-preview'));
    check('предпросмотр кода в бронях', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))
      && text('#rf-preview-out').includes('обновится в бронях: 2')), text('#rf-preview-out'));
    const still = (await apiJson('GET', `/api/stays/guests/${g.id}`)).body;
    check('предпросмотр ничего не сохранил', still.vip_code_id === c13.id && !still.special);
    click($('[data-save]'));
    const saved = await pollApi(`/api/stays/guests/${g.id}`, b => b.vip_code_id === c03.id);
    check('профиль: особый и новый код', saved.special === true && saved.vip_code_id === c03.id && saved.main_current === 2);
    const after = await Promise.all([r1, r2].map(r => apiJson('GET', `/api/stays/reservations/${r.id}`).then(x => x.body)));
    check('код обновился в обеих будущих бронях', after.every(r => r.vip_code_id === c03.id), JSON.stringify(after.map(r => r.vip_code_id)));
  
    /* без галочки брони не трогаем */
    MODS.forms.openGuestForm(g.id);
    await waitFor(() => !!$('#gf-code'));
    change($('#gf-code'), String(c13.id));
    await waitFor(() => !$('#gf-upd-row').hidden);
    $('#gf-upd').checked = false;
    click($('[data-save]'));
    await pollApi(`/api/stays/guests/${g.id}`, b => b.vip_code_id === c13.id);
    const kept = (await apiJson('GET', `/api/stays/reservations/${r1.id}`)).body;
    check('галочка снята — бронь сохранила прежний код', kept.vip_code_id === c03.id);
  
    /* раздел «Гости»: фильтр «◆ Особые» и колонка кода */
    Object.assign(MODS.guests.staysGuests, MODS.guests.staysGuestsEmpty());
    window.navigate('guests');
    await waitFor(() => !!$('#gl-total'));
    input($('#gl-q'), `профиль${uniq}`.toLowerCase());
    check('в списке оба гостя', await waitFor(() => $$('[data-gl-row]').length === 2));
    check('колонка «VIP-код» с кодом гостя', text(`[data-gl-row="${g.id}"] [data-gl-code]`) === '13', text(`[data-gl-row="${g.id}"]`));
    check('◆ у особого гостя', text(`[data-gl-row="${g.id}"]`).includes('◆') && !text(`[data-gl-row="${plain.id}"]`).includes('◆'));
    const old = $('#gl-total');
    $('#gl-special').checked = true; change($('#gl-special'));
    check('фильтр «◆ Особые»', await waitFor(() => $$('[data-gl-row]').map(tr => Number(tr.dataset.glRow)).join() === String(g.id)),
      text('#gl-total'));
    Object.assign(MODS.guests.staysGuests, MODS.guests.staysGuestsEmpty());
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  /* 10 · семейное дерево: визуальный редактор в карточке гостя (addendum §4) */
  async function familyEditor() {
    console.log('\n10 · Семейное дерево: визуальный редактор');
    const mk = (last, first, gender) => apiJson('POST', '/api/stays/guests', { last_name: last + uniq, first_name: first, gender })
      .then(r => r.body);
    const grandma = await mk('Бабушкина', 'Анна', 'f');
    const mother = await mk('Матвеева', 'Ольга', 'f');
    const ivan = await mk('Семьин', 'Иван', 'm');
    const maria = await mk('Семьина', 'Мария', 'f');
    const stranger = await mk('Чужов', '<i>Пётр</i>', 'm');
    const father = await mk('Отцов', 'Николай', 'm');
    const link = (a, b, kind) => apiJson('POST', `/api/stays/guests/${a.id}/links`, { guest_id: b.id, kind });
    for (const [a, b, kind] of [[grandma, mother, 'parent'], [mother, ivan, 'parent'], [ivan, maria, 'spouse']]) await link(a, b, kind);
    const fam = async id => (await apiJson('GET', `/api/stays/guests/${id}/family`)).body;
    const centre = () => Number($('#gc-family .ft-centre')?.dataset.ftPerson);
    const tree = () => text('#gc-family .ft-tree');
    const toastHas = s => waitFor(() => text('#toast-host').includes(s));
  
    window.navigate('stays');
    await waitFor(() => $$('#view-stays [data-stab]').length > 0);
    MODS.forms.openGuestCard(ivan.id);
    check('дерево в карточке гостя: Иван в центре', await waitFor(() => centre() === ivan.id));
    check('родитель сверху, супруга рядом', tree().includes('Матвеева' + uniq) && tree().includes('мать')
      && tree().includes('Семьина' + uniq) && !!$('#gc-family [data-ft-former]'));
    check('редактор: кнопки «+ родитель / + супруг(а) / + партнёр / + ребёнок»', ['parent', 'spouse', 'partner', 'child']
      .every(k => !!$(`#gc-family [data-ft-add="${k}"]`)));
  
    /* пример владельца: Ивану и Марии — сын, Мария выбрана вторым родителем */
    click($('#gc-family [data-ft-add="child"]'));
    check('панель «Добавить ребёнка»', await waitFor(() => !!$('#gc-family [data-ft-child-mode="new"]')));
    click($('#gc-family [data-ft-child-mode="new"]'));
    input($('#gc-family [data-ft-last]'), 'Семьин' + uniq);
    input($('#gc-family [data-ft-first]'), 'Сын');
    click($(`#gc-family [data-ft-second-pick="${maria.id}"]`));
    check('Мария выбрана вторым родителем', !!$('#gc-family [data-ft-second-clear]'));
    change($('#gc-family [data-ft-gender]'), 'm');
    click($('#gc-family [data-ft-create]'));
    check('сын появился в дереве снизу', await waitFor(() => tree().includes('Сын') && tree().includes('сын')), tree());
    const son = (await fam(ivan.id)).people.find(p => p.name.includes('Сын'));
    const sonFam = son ? await fam(son.id) : { parents: [] };
    check('у сына оба родителя — Иван и Мария', son && [ivan.id, maria.id].every(p => sonFam.parents.some(([c, x]) => c === son.id && x === p)),
      JSON.stringify(sonFam.parents));
  
    click($(`#gc-family .ft-tree [data-ft-person="${mother.id}"]`));
    check('клик по матери — она в центре', await waitFor(() => centre() === mother.id));
    click($(`#gc-family .ft-tree [data-ft-person="${grandma.id}"]`));
    check('клик по бабушке — она в центре', await waitFor(() => centre() === grandma.id));
    const kin = text('#gc-family .ft-kin');
    check('у бабушки Ивана в «Все родственники» — правнук', kin.includes('Сын') && /правнук/.test(kin) && kin.includes('внук'), kin);
    click($('#gc-family [data-ft-home]'));
    check('«← к Ивану» возвращает в центр', await waitFor(() => centre() === ivan.id));
  
    /* запрет третьего родителя: тост с текстом сервера */
    click($(`#gc-family .ft-tree [data-ft-person="${son.id}"]`));
    await waitFor(() => centre() === son.id);
    click($('#gc-family [data-ft-add="parent"]'));
    await waitFor(() => !!$('#gc-family [data-ft-q]'));
    input($('#gc-family [data-ft-q]'), 'Чужов' + uniq);
    check('поиск гостя для связи', await waitFor(() => !!$(`#gc-family [data-ft-pick="${stranger.id}"]`)));
    check('имя в поиске экранировано', !$('#gc-family i'));
    click($(`#gc-family [data-ft-pick="${stranger.id}"]`));
    check('третий родитель — тост с текстом сервера', await toastHas('У ребёнка не больше двух родителей'), text('#toast-host'));
    check('третий родитель не добавлен', (await fam(son.id)).parents.filter(([c]) => c === son.id).length === 2);
    /* новый третий родитель: кнопка заперта с пояснением; в обход — сервер отказывает и гостя не создаёт */
    click($('#gc-family [data-ft-add="parent"]'));
    await waitFor(() => !!$('#gc-family [data-ft-create]'));
    check('два родителя: «Создать и связать» заперта с пояснением', $('#gc-family [data-ft-create]').disabled
      && text('#gc-family [data-ft-blocked]').includes('два родителя'));
    input($('#gc-family [data-ft-last]'), 'Лишний' + uniq);
    $('#gc-family [data-ft-create]').disabled = false;
    $('#toast-host').innerHTML = '';
    click($('#gc-family [data-ft-create]'));
    check('новый третий родитель — тост с текстом сервера', await toastHas('У ребёнка не больше двух родителей'), text('#toast-host'));
    check('новый третий родитель — гость не создан', !(await apiJson('GET', `/api/stays/guests?q=${encodeURIComponent('Лишний' + uniq)}`)).body.length);
  
    /* «бывшие» у супругов: кнопкой «развод» из блока действующего, «вернуть» — из блока бывших */
    click($('#gc-family [data-ft-home]'));
    await waitFor(() => centre() === ivan.id);
    click($('#gc-family [data-ft-former]'));
    check('«бывшие» сохранены', await waitFor(async () =>
      (await fam(ivan.id)).links.some(l => l.kind === 'spouse' && l.former)));
    click($('#gc-family [data-ft-former-off]'));
    check('«бывшие» сняты', await waitFor(async () =>
      (await fam(ivan.id)).links.some(l => l.kind === 'spouse' && !l.former)));
  
    /* второй родитель Ивана через поиск — и удаление связи крестиком на линии */
    click($('#gc-family [data-ft-add="parent"]'));
    await waitFor(() => !!$('#gc-family [data-ft-q]'));
    input($('#gc-family [data-ft-q]'), 'Отцов' + uniq);
    await waitFor(() => !!$(`#gc-family [data-ft-pick="${father.id}"]`));
    click($(`#gc-family [data-ft-pick="${father.id}"]`));
    check('отец добавлен сверху', await waitFor(() => tree().includes('Отцов' + uniq) && tree().includes('отец')), tree());
    const fl = (await fam(ivan.id)).links.find(l => l.kind === 'parent' && l.a === father.id && l.b === ivan.id);
    click($(`#gc-family [data-ft-del="${fl?.id}"]`));
    check('связь удалена крестиком', await waitFor(() => !tree().includes('Отцов' + uniq)), tree());
    check('API: связи с отцом нет', !(await fam(ivan.id)).links.some(l => l.a === father.id));
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#modal').innerHTML));
    click($('#modal [data-close]'));
    await sleep(200);
  
    /* карточка брони: дерево только для чтения */
    const code = 'FT' + uniq;
    const { cat } = await fundCategory(code, [code + '-1']);
    const ci = addDays(serverToday(), 70);
    const res = (await apiJson('POST', '/api/stays/reservations', { number: code, check_in: ci, check_out: addDays(ci, 2),
      category_id: cat.id, occupants: [{ guest_id: ivan.id, role: 'main', date_from: ci, date_to: addDays(ci, 2) }] })).body.result;
    MODS.stays.openReservationCard(res.id);
    await waitFor(() => !!$(`#modal [data-family="${ivan.id}"]`));
    click($(`#modal [data-family="${ivan.id}"]`));
    const box = `#modal [data-family-box="${ivan.id}"]`;
    check('карточка брони: дерево семьи', await waitFor(() => !!$(`${box} .ft-centre`) && text(`${box} .ft-kin`).includes('сын')),
      text(box));
    check('карточка брони: только просмотр', !$(`${box} [data-ft-add]`) && !$(`${box} [data-ft-del]`) && !$(`${box} [data-ft-former]`));
    click($('#modal [data-close]'));
    await sleep(200);
  }
  
  /* 11 · пожелания гостя (часть 2 §5): «Первая линия» в карточке → следующая бронь на первой линии */
  async function guestPrefs() {
    console.log('\n11 · Пожелания гостя к объекту');
    const day = n => addDays(serverToday(), n);
    const code = 'PF' + uniq;
    const d = await apiJson('POST', '/api/stays/fund/draft', { valid_from: serverToday() });
    let rev = d.body.rev;
    const step = async (path, body) => {
      const r = await apiJson('POST', '/api/stays/fund/draft/' + path, { draft_id: d.body.id, rev, ...body });
      if (r.status !== 200) throw new Error(`черновик фонда ${path}: ${r.status} ${JSON.stringify(r.body)}`);
      rev = r.body.rev;
      return r.body;
    };
    const snap = (await apiJson('GET', '/api/stays/fund/snapshot?date=' + serverToday())).body;
    const cat = await step('categories', { code, title: code, kind_id: snap.kinds.find(k => k.title === 'вилла').id, escorted: true, weight: 4 });
    const second = await step('groups', { title: 'Вторая линия ' + uniq });
    const first = await step('groups', { title: 'Первая линия ' + uniq });
    const far = await step('units', { label: code + '-1', category_id: cat.id, group_id: second.id });
    const near = await step('units', { label: code + '-2', category_id: cat.id, group_id: first.id });
    await step('publish', {});
    const guest = (await apiJson('POST', '/api/stays/guests', { last_name: 'Линейный' + uniq })).body;
    const book = async (ci, co) => (await apiJson('POST', '/api/stays/reservations', { number: `PF${uniq}-${ci}`, check_in: day(ci), check_out: day(co),
      category_id: cat.id, occupants: [{ guest_id: guest.id, role: 'main', date_from: day(ci), date_to: day(co) }] })).body.result;
    const first40 = await book(40, 42);
    check('без пожеланий бронь — по порядку объектов', first40.segments[0].unit_id === far.id);
  
    MODS.stays.invalidateStaysFund();          // фонд в кэше интерфейса — до новой категории
    window.navigate('stays');
    await waitFor(() => $$('#view-stays [data-stab]').length > 0);
    MODS.forms.openGuestCard(guest.id);
    check('в карточке гостя есть блок «Предпочитает»', await waitFor(() => !!$('#gc-prefs [data-pref-add]')));
    /* фонд карточки — со свежим узлом: кэш мог заполниться прежним фондом раньше паблиша,
       карточка взяла его из кэша — ждём, пока список обновится (аналог ожидания панели фильтров) */
    await waitFor(() => [...$$('#gc-prefs [data-pref-ref] option')].some(o => o.textContent.includes('Вторая линия ' + uniq)), 20000);
    change($('#gc-prefs [data-pref-kind]'), 'group');
    const opt = [...$$('#gc-prefs [data-pref-ref] option')].find(o => o.textContent.includes('Первая линия ' + uniq));
    check('узел «Первая линия» в списке', !!opt);
    if (opt) change($('#gc-prefs [data-pref-ref]'), opt.value);
    click($('#gc-prefs [data-pref-add]'));
    check('бронь переедет — показан предпросмотр с «Применить»', await waitFor(() => !!$('#gc-prefs [data-pref-apply]')
      && text('#gc-pref-out').includes('PF' + uniq)), text('#gc-prefs'));
    const stillFar = (await apiJson('GET', `/api/stays/reservations/${first40.id}`)).body.segments[0].unit_id;
    check('предпросмотр ничего не сохранил', stillFar === far.id && (await apiJson('GET', `/api/stays/guests/${guest.id}/prefs`)).body.length === 0);
    click($('#gc-prefs [data-pref-apply]'));
    check('пожелание добавлено и показано', await waitFor(() => [...$$('#gc-prefs [data-pref-row]')].some(r => r.textContent.includes('Первая линия ' + uniq))), text('#gc-prefs'));
    const saved = (await apiJson('GET', `/api/stays/guests/${guest.id}/prefs`)).body;
    check('пожелание сохранено на сервере', saved.length === 1 && saved[0].kind === 'group' && saved[0].ref_id === first.id, JSON.stringify(saved));
    click($('#modal [data-close]'));
    await sleep(200);
  
    check('после пожелания прежняя бронь переехала на первую линию сразу',
      (await apiJson('GET', `/api/stays/reservations/${first40.id}`)).body.segments[0].unit_id === near.id);
    const r = await book(45, 47);
    check('следующая бронь встала на первую линию', r.segments[0].unit_id === near.id, JSON.stringify(r.segments));
    MODS.stays.openReservationCard(r.id);
    check('на карточке брони «пожелание выполнено»', await waitFor(() => $('[data-pref-status="met"]')?.textContent.includes('пожелание выполнено')), text('#modal'));
    click($('#modal [data-close]'));
    await sleep(200);
    check('нет мусора в DOM', !/undefined|NaN|\[object Object\]/.test($('#view-stays').innerHTML));
  }
  
  /* уровень «с фамилиями» без права записи: дерево в карточке брони — без кнопок редактора */
  async function familyReadOnly() {
    const day = (await apiJson('GET', `/api/stays/day?date=${serverToday()}`)).body;
    const row = (day.in_house || []).find(r => r.guests?.some(g => g.relatives?.length));
    if (!row) { check('табло дня: семья среди проживающих (демо)', false); return; }
    const gid = row.guests.find(g => g.relatives?.length).guest_id;
    MODS.stays.openReservationCard(row.reservation_id);
    await waitFor(() => !!$(`#modal [data-family="${gid}"]`));
    click($(`#modal [data-family="${gid}"]`));
    const box = `#modal [data-family-box="${gid}"]`;
    check('«с фамилиями»: семейное дерево в карточке брони', await waitFor(() => !!$(`${box} .ft-centre`)
      && text(`${box} .ft-kin`).length > 0), text(box));
    check('«с фамилиями» без права записи: дерево только для чтения', !$(`${box} [data-ft-add]`) && !$(`${box} [data-ft-del]`));
    click($('#modal [data-close]'));
    await sleep(200);
  }
  
  /* выход уже нажат: вход другим логином тем же путём, что в main (JSON-вход + bootApp) */
  async function oooAndBlocksDisplay() {
    console.log('\n12 · OOO, блоки и овербукинг на шахматке, в «Загрузке» и на табло');
    const next = addDays(serverToday().slice(0, 8) + '01', 40).slice(0, 8) + '01';
    const day = n => addDays(next, n - 9);
    const one = await fundCategory('OV' + uniq, ['OV' + uniq + '-1']);
    const two = await fundCategory('BL' + uniq, ['BL' + uniq + '-1', 'BL' + uniq + '-2', 'BL' + uniq + '-3']);
    const unit = one.units[0].id;
    const g = (await apiJson('POST', '/api/stays/guests', { last_name: 'Овербук' + uniq })).body;
    const res = (await apiJson('POST', '/api/stays/reservations', { number: 'OV' + uniq, check_in: day(11), check_out: day(13),
      category_id: one.cat.id, occupants: [{ guest_id: g.id, role: 'main', date_from: day(11), date_to: day(13) }] })).body.result;
    /* OOO с вечера day(10) до утра day(14): единственный объект категории недоступен — бронь без объекта */
    const ooo = await apiJson('POST', '/api/stays/ooo', { unit_id: unit, start: day(10), end: day(14), reason: 'Замена окон' });
    check('OOO создано', ooo.status === 200, JSON.stringify(ooo.body));
    const nights = {}; for (let i = 15; i <= 17; i++) nights[day(i)] = i === 16 ? 2 : 1;
    const blk = await apiJson('POST', '/api/stays/blocks', { title: 'Конгресс', start: day(15), end: day(18), grid: { [two.cat.id]: nights } });
    check('блок создан', blk.status === 200, JSON.stringify(blk.body));
  
    window.navigate('stays');
    await openMonth(day(9));
    await resetFilters();
    await setCheck(`[data-sf-cat="${one.cat.id}"]`, true);
    await setCheck(`[data-sf-cat="${two.cat.id}"]`, true);
    const bar = await waitFor(() => !!$(`[data-unit-row="${unit}"] [data-hold]`));
    check('OOO — красная полоса с причиной', bar && /Замена окон/.test(text(`[data-unit-row="${unit}"] [data-hold]`)));
    check('OOO — подсказка с половинками', /с вечера/.test($(`[data-unit-row="${unit}"] [data-hold]`)?.title || '')
      && /до утра/.test($(`[data-unit-row="${unit}"] [data-hold]`)?.title || ''), $(`[data-unit-row="${unit}"] [data-hold]`)?.title);
    const blocks = $$('#view-stays .sb-grid [data-block]');
    check('слоты блока — две полосы (остаток 1, 2, 1: слот 1 склеен, слот 2 — одна ночь)', blocks.length === 2, String(blocks.length));
    check('полосы блока не перетаскиваются', blocks.every(b => b.getAttribute('draggable') === 'false'));
    check('полоса блока — название блока', blocks.every(b => b.textContent.trim() === 'Конгресс'));
    check('слоты 1 и 2', blocks.map(b => b.dataset.slot).sort().join() === '1,2');
    check('«Не распределено»: овербукинг красным', await waitFor(() => !!$('.sb-unassigned.overbooked')) && /Не распределено/.test(text('#stays-body')));
    click(blocks[0]);
    check('клик по полосе блока — карточка блока', await waitFor(() => /Конгресс/.test(text('#modal .modal-head'))), text('#modal'));
    click($('#modal [data-close]'));
  
    /* «Загрузка»: «Свободно» −1 красным (бронь без объекта) */
    /* «Свободно» считается по всему выбранному: только категория с овербукингом, иначе её минус
       гасят свободные объекты другой категории */
    await setCheck(`[data-sf-cat="${two.cat.id}"]`, false);
    await openMonth(day(9), 'occupancy');
    check('«Загрузка» открылась', await waitFor(() => $$('#stays-body .oc-head [data-day]').length > 0));
    const neg = await waitFor(() => $$('#stays-body [data-oc-group="total"] .oc-neg').some(c => c.textContent.trim() === '-1'));
    check('«Загрузка»: «Свободно» −1 красным', neg, $$('#stays-body .oc-neg').map(c => c.textContent).join(','));
  
    /* табло дня: OOO начинается — в «Требуют внимания» */
    MODS.board.boardState.day = day(10); MODS.board.boardState.tab = 'attention';
    click($('#view-stays [data-stab="day"]'));
    check('табло: OOO в «Требуют внимания»', await waitFor(() => !!$('#stays-body .db-ooo')) && /начинается/.test(text('#stays-body .db-ooo')),
      text('#stays-body'));
    MODS.board.boardState.day = day(12); MODS.board.boardState.tab = 'attention';
    click($('#view-stays [data-stab="day"]'));
    check('табло: овербукинг в «Требуют внимания»', await waitFor(() => !!$(`#stays-body [data-db-row="${res.id}"]`))
      && /овербукинг/.test(text(`#stays-body [data-db-row="${res.id}"]`)));
    MODS.board.boardState.tab = 'arrivals';
  }
  
  /* вкладки «Блоки» и «OOO» (задача 7): список, карточка с сеткой, помощник, правка ночей, нехватка, 409 */
  async function blocksAndOooTabs() {
    console.log('\n13 · Вкладки «Блоки» и «OOO»');
    const next = addDays(serverToday().slice(0, 8) + '01', 75).slice(0, 8) + '01';
    const day = n => addDays(next, n - 9);
    const cat = await fundCategory('TB' + uniq, ['TB' + uniq + '-1', 'TB' + uniq + '-2']);
    const cell = (iso, cid = cat.cat.id) => $(`#modal [data-bg-c="${cid}"][data-bg-n="${iso}"]`);
    const shiftClick = el => el?.dispatchEvent(new window.MouseEvent('click', { bubbles: true, shiftKey: true }));
  
    window.navigate('stays');
    await openMonth(day(9));
    check('вкладки «Блоки» и «OOO» есть', !!$('#view-stays [data-stab="blocks"]') && !!$('#view-stays [data-stab="ooo"]'));
    click($('#view-stays [data-stab="blocks"]'));
    check('вкладка «Блоки» открылась', await waitFor(() => !!$('#stays-body #bl-new')));
  
    /* новый блок помощником «заполнить» */
    click($('#bl-new'));
    check('карточка нового блока: сетка и помощник', await waitFor(() => !!$('#bg-title') && !!$('#bg-fill')));
    input($('#bg-title'), 'Съезд ' + uniq);
    change($('#bg-start'), day(10)); change($('#bg-end'), day(14));
    check('сетка: ночи блока — 4 столбца, месяц в шапке', $$('#modal [data-bg-h]').length === 4 && $$('#modal .bg-month').length >= 1,
      String($$('#modal [data-bg-h]').length));
    change($('#bg-fill-cat'), String(cat.cat.id));
    change($('#bg-fill-from'), day(10)); change($('#bg-fill-to'), day(13)); input($('#bg-fill-qty'), '2');
    click($('#bg-fill'));
    check('помощник проставил клетки', cell(day(10))?.textContent.trim() === '2' && cell(day(13))?.textContent.trim() === '2');
    /* выделение: клик + shift-клик, «задать число» */
    click(cell(day(11))); shiftClick(cell(day(12)));
    check('выделено две клетки', $$('#modal .bg-cell.sel').length === 2, String($$('#modal .bg-cell.sel').length));
    input($('#bg-qty'), '1'); click($('#bg-set'));
    check('«задать число» для выделения', cell(day(11)).textContent.trim() === '1' && cell(day(12)).textContent.trim() === '1'
      && cell(day(10)).textContent.trim() === '2');
    click($('#rf-preview'));
    check('предпросмотр блока', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))));
    click($('[data-save]'));
    const mine = (await pollApi('/api/stays/blocks?limit=200&q=' + encodeURIComponent('Съезд ' + uniq), b => b.rows.length > 0)).rows[0];
    check('блок создан на сервере', !!mine && mine.nights === 4, JSON.stringify(mine) + ' ' + text('#modal'));
    if (!mine) return;
    const saved = (await apiJson('GET', '/api/stays/blocks/' + mine.id)).body;
    check('сетка на сервере', saved.grid[cat.cat.id][day(10)] === 2 && saved.grid[cat.cat.id][day(11)] === 1, JSON.stringify(saved.grid));
    click($('#modal [data-close]'));
  
    /* полосы на шахматке */
    click($('#view-stays [data-stab="units"]'));
    await waitFor(() => !!$('#stays-body .sb-head'));
    await resetFilters();
    await setCheck(`[data-sf-cat="${cat.cat.id}"]`, true);
    check('блок — полосы на шахматке', await waitFor(() => $$('#view-stays .sb-grid [data-block]').length > 0));
  
    /* быстрая правка ночей из списка */
    click($('#view-stays [data-stab="blocks"]'));
    check('список блоков: строка нового блока', await waitFor(() => !!$(`[data-bl-row="${mine.id}"]`)), text('#stays-body'));
    check('список: остатки по категориям', /до 2/.test(text(`[data-bl-row="${mine.id}"]`)), text(`[data-bl-row="${mine.id}"]`));
    click($(`[data-bl-row="${mine.id}"]`));
    check('карточка блока: название и сохранённые клетки', await waitFor(() => $('#bg-title')?.value === 'Съезд ' + uniq
      && cell(day(10))?.textContent.trim() === '2'));
    click(cell(day(10))); input($('#bg-qty'), '1'); click($('#bg-set'));
    click($('[data-save]'));
    const edited = await pollApi('/api/stays/blocks/' + mine.id, b => b.version > saved.version);
    check('быстрая правка ночи сохранена', edited.grid[cat.cat.id][day(10)] === 1 && edited.version === saved.version + 1, JSON.stringify(edited.grid));
    click($('#modal [data-close]'));
  
    /* блок с нехваткой: 3 при двух объектах */
    const nights = { [day(20)]: 3 };
    const lack = await apiJson('POST', '/api/stays/blocks', { title: 'Нехватка ' + uniq, start: day(20), end: day(21), grid: { [cat.cat.id]: nights } });
    check('блок с нехваткой создан', lack.status === 200, JSON.stringify(lack.body));
    const lackId = lack.body.result.id;
    click($('#view-stays [data-stab="units"]'));
    click($('#view-stays [data-stab="blocks"]'));
    check('список обновился', await waitFor(() => !!$(`[data-bl-row="${lackId}"]`)));
    const sh = $('#bl-short');
    sh.checked = true; change(sh);
    check('фильтр «с нехваткой»: блок с нехваткой остался, обычный ушёл',
      await waitFor(() => !!$(`[data-bl-row="${lackId}"]`) && !$(`[data-bl-row="${mine.id}"]`)), text('#stays-body'));
    check('нехватка красным в строке', /нехватка/i.test(text(`[data-bl-row="${lackId}"]`)));
    click($(`[data-bl-row="${lackId}"]`));
    check('карточка: нехватка по клетке и сводка', await waitFor(() => !!$('#modal [data-block-short]') && !!$('#modal .bg-cell.short')),
      text('#modal'));
    /* 409 по stays.overbook: ответ сервера подменён — проверяется только реакция интерфейса */
    const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    fetchStub = async (p, o = {}, real) => {
      if (/\/api\/stays\/blocks/.test(p) && o.method === 'PUT' && !/preview=1/.test(p)) {
        return json({ detail: { message: 'Нет объекта для брони ТЕСТ', overbook: true,
          diff: { moved: [], warnings_added: [], warnings_removed: [], coverage_changes: [], load_changes: [] } } }, 409);
      }
      const r = await real();
      if (/preview=1/.test(p) && o.method === 'PUT') return json({ ...(await r.json()), overbook_refused: 'Нет объекта для брони ТЕСТ' }, r.status);
      return r;
    };
    click($('#rf-preview'));
    check('отказ овербукинга: «Не сохранится», применить недоступно', await waitFor(() => /Не сохранится/.test(text('#rf-preview-out'))
      && $('[data-save]').disabled), text('#rf-preview-out'));
    $('[data-save]').disabled = false; click($('[data-save]'));
    check('409: текст сервера в тосте, применить недоступно', await waitFor(() => /Нет объекта для брони ТЕСТ/.test(text('#toast-host')) && $('[data-save]').disabled),
      text('#toast-host'));
    fetchStub = null;
    click($('#modal [data-close]'));
    sh.checked = false;
  
    /* OOO: список, форма с половинками, переезд гостя в предпросмотре, фильтр по узлу */
    const g = (await apiJson('POST', '/api/stays/guests', { last_name: 'Ремонтов' + uniq })).body;
    const res = (await apiJson('POST', '/api/stays/reservations', { number: 'OO' + uniq, check_in: day(11), check_out: day(13),
      category_id: cat.cat.id, occupants: [{ guest_id: g.id, role: 'main', date_from: day(11), date_to: day(13) }] })).body.result;
    const unitId = res.segments[0].unit_id;
    click($('#view-stays [data-stab="ooo"]'));
    check('вкладка «OOO» открылась', await waitFor(() => !!$('#stays-body #oo-new')));
    click($('#oo-new'));
    check('форма OOO: подсказка про имена гостей', await waitFor(() => /без имён гостей — видно всем/.test(text('[data-hf-hint]'))));
    change($('#hf-unit'), String(unitId));
    change($('#hf-start'), day(10)); change($('#hf-end'), day(14));
    $('#hf-start-am').checked = false; $('#hf-end-pm').checked = false;
    input($('#hf-title'), 'Ремонт ' + uniq);
    click($('#rf-preview'));
    check('предпросмотр OOO: гость переезжает', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))
      && /Бронь/.test(text('#rf-preview-out')) && /→/.test(text('#rf-preview-out'))), text('#rf-preview-out'));
    click($('[data-save]'));
    check('OOO в списке', await waitFor(() => $$('#stays-body [data-oo-row]').some(r => r.textContent.includes('Ремонт ' + uniq))), text('#stays-body'));
    const row = $$('#stays-body [data-oo-row]').find(r => r.textContent.includes('Ремонт ' + uniq));
    check('половинки в строке: с вечера / до утра', /с вечера/.test(row.textContent) && /до утра/.test(row.textContent), row.textContent);
    /* фильтр по узлу дерева */
    const snap = (await apiJson('GET', '/api/stays/fund/snapshot?date=' + serverToday())).body;
    const unit = snap.units.find(u => u.id === unitId);
    const other = snap.groups.find(x => !unit.path.includes(x.id));
    await setCheck(`[data-sf-group="${unit.group_id}"]`, true);
    check('фильтр по узлу: OOO остался', await waitFor(() => $$('#stays-body [data-oo-row]').some(r => r.textContent.includes('Ремонт ' + uniq))));
    if (other) {
      await resetFilters();
      await setCheck(`[data-sf-group="${other.id}"]`, true);
      check('фильтр по другому узлу: OOO ушло', await waitFor(() => !$$('#stays-body [data-oo-row]').some(r => r.textContent.includes('Ремонт ' + uniq))));
    }
    await resetFilters();
    /* сортировка и поиск по причине */
    click($('#stays-body [data-oo-sort="reason"]'));
    check('сортировка по причине', await waitFor(() => /↑/.test(text('#stays-body [data-oo-sort="reason"]'))));
    input($('#oo-q'), 'Ремонт ' + uniq);
    check('поиск по причине', await waitFor(() => $$('#stays-body [data-oo-row]').length === 1), String($$('#stays-body [data-oo-row]').length));
    /* правка: клик по строке, подставлена причина */
    click($('#stays-body [data-oo-row]'));
    check('правка OOO: причина подставлена', await waitFor(() => $('#hf-title')?.value === 'Ремонт ' + uniq));
    click($('#hf-delete'));
    check('удаление OOO — с предпросмотром', await waitFor(() => /Что изменится/.test(text('#rf-preview-out'))));
    click($('[data-save]'));
    check('OOO удалено', await waitFor(() => $$('#stays-body [data-oo-row]').length === 0));
  }
  
  async function relogin(username) {
    await sleep(300);
    /* Смену сессии должен завершать транспорт приложения: он атомарно
       публикует новый auth context до запуска оболочки. Прямой fetch
       менял cookie под старой вкладкой, поэтому защита её перезагружала. */
    const code = await window.scenarioCode(username);
    await MODS.core.api('/api/auth/login', { method: 'POST',
      body: { username, password: username === 'admin' ? ADMIN_PASSWORD : DEMO_PASSWORD } });
    const result = await MODS.core.api('/api/auth/factor/verify', { method: 'POST', body: { code } });
    if (!result.auth_context) return false;
    await MODS.app.bootApp();
    return !$('#app').classList.contains('hidden');
  }
  
  async function main() {
  
    await waitFor(() => !$('#app').classList.contains('hidden'), 30000);
    check('вход выполнен', !$('#app').classList.contains('hidden'), text('#login-error'));
    await sleep(500);
    if (LOGIN === 'admin') {
      await settingsScreens();
      await unitsBoard();
      await butlersAndDay();
      await occupancyAndFund();
      await moreForms();
      await savedFilters();
      await flagMidMonth();
      await formFundOnCheckIn();
      await escortBookingForm();
      await escortScreens();
      await bookingsTab();
      await guestsTab();
      await guestProfileCode();
      await familyEditor();
      await guestPrefs();
      await oooAndBlocksDisplay();
      await blocksAndOooTabs();
    } else {
      await roleSmoke();
      if (LOGIN === 'ivanov') {
        await butlerBoard();
        await butlerEdits();
        await butlerMine();
      }
    }
  
    console.log(`\n=== ошибки консоли ===`);
    const errs = [...new Set(consoleErrors.map(e => e.slice(0, 240)))];
    errs.length ? errs.forEach(e => console.log('  ' + e)) : console.log('  нет');
    failed += errs.length;
    console.log(`\nИТОГ: проверок пройдено ${passed}, провалено ${failed}`);
    return { passed, failed };
  }
  
  
  return await main();
}
