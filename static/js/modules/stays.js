/* ══════════════════════════════════════════════════════════════════════
   РАЗДЕЛ «ШАХМАТКА» — фонд, гости, брони, сопровождение батлерами
   (спецификация docs/superpowers/specs/2026-10-23-stays-chessboard-design.md).
   Вкладки: шахматка объектов, шахматка батлеров, табло дня, сводная загрузка.
   Полосы броней — по половинкам суток (PoC §5): позиция = ordinal·2 + half.
   Сервер сам решает, какие поля гостя видны (§8): без прав полос нет фамилий.
   Модуль на lit-html (ADR-0013, раздел 7): разметка — шаблоны, вставки экранируются сами.
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

import { can, navigate, registerModule } from '../app.js';
import {
  $, $$, api, authContextIsCurrent, authContextSnapshot, closeModal, dateRu, downloadBlob, loadGenerationFor,
  MONTHS, openModal, scrollBehavior, state, textOn, todayISO, toast, WD_SHORT,
} from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { dataState } from '../ui/data_state.js';
import { periodNav } from '../ui/period_nav.js';
import { renderBookings } from './stays_bookings.js';
import { openBlockCard, renderBlocksTab } from './stays_blocks.js';
import { openOooForm, renderOooTab } from './stays_ooo.js';
import { renderMine } from './stays_mine.js';
import { guestPickContent } from '../ui/guest_picker.js';
import { openBoardFamily } from './stays_family_canvas.js';
import { renderFamilyTree } from './stays_family.js';
import { reservationEditLeasePath } from './stays_edit_lease.js';
import {
  STAYS_COMPANION, openCoverageForm, openGroupForm, openGuestCard, openReservationForm, openStatusForm, openTransferForm,
  relativesView,
} from './stays_forms.js';
import { boardState, renderButlersBoard, renderDayBoard, renderOccupancyGrid } from './stays_board.js';
import { filterPanelTemplate, STAYS_SORTS, staysSortRows } from './stays_filters.js';
import { previewStaysPdf, printStaysBoard } from './stays_print.js';
import { paletteRegister } from '../ui/palette.js';
import { taskContextAction } from './task_context.js';

registerModule({ views: { stays: enterStays, mystays: loadMyStays } });

/* палитра команд (⌘K): создание брони — с правом; поиск гостей живёт в самой палитре */
paletteRegister({ id: 'stays.new-booking', title: 'Создать бронь', hint: 'шахматка',
  when: () => can('stays.edit'), run: () => openReservationForm(null, {}) });

/* вкладки шахматки — оперативные (сезон «время × объекты»); справочник гостей вынесен
   в самостоятельный раздел «Гости» (ревью UI 22.11.2026), там же создание гостей батлером */
const STAYS_TABS = [['units', 'Объекты'], ['butlers', 'Батлеры'], ['day', 'Табло дня'], ['occupancy', 'Загрузка'], ['bookings', 'Брони'],
  ['blocks', 'Блоки'], ['ooo', 'OOO']];
/* «Особый гость» — ◆ у имени; VIP-код брони — рядом с главным гостем (правила сопровождения §6) */
export const STAYS_SPECIAL_MARK = '◆ ';
export const STAYS_ESCORT_MODE = { rules: 'по правилам', required: 'требуется', declined: 'не требуется (гость отказался)' };
/* Направление объявляет заголовок таблицы. Стрелка внутри кнопки нужна только зрительно. */
export function staysSortHeader(list, key, title) {
  const direction = list.sort === key ? (list.dir === 'asc' ? 'ascending' : 'descending') : nothing;
  const arrow = direction === nothing ? '' : direction === 'ascending' ? ' ↑' : ' ↓';
  const button = html`<button type="button" class="inline-action">${title}<span aria-hidden="true">${arrow}</span></button>`;
  return { direction, button };
}

export const staysGuestMarkView = special => (special ? html`<span class="sb-star">${STAYS_SPECIAL_MARK}</span>` : nothing);
export const staysCodeTagView = code => (code ? html` <span class="badge muted" data-vip-code>${code}</span>` : nothing);

/* месяц видов — общий state.year / state.month (как Табель и График, §6); фильтры — одна
   панель на все виды (§7); collapsed — разделы дерева, свёрнутые / развёрнутые пользователем */
export const staysState = {
  tab: 'units', filters: staysEmptyFilters(),
  nextDayBoard: false, shortcutReturn: null, familyReturnFocus: null,
  sort: { by: 'tree', dir: 'asc', grouped: true }, collapsed: {},
  ocOpen: {}, ocMode: 'pct', focusDay: null,
};
export function staysEmptyFilters() {
  return { group_ids: [], category_ids: [], flag_ids: [], kind_ids: [], escorted: false, special: false, vip_code_ids: [], q: '' };
}

/* PoC §5.1: ordinal как в Python date.toordinal() — клиент и сервер считают позиции одинаково */
export function staysOrdinal(y, m, d) { return Math.round(Date.UTC(y, m - 1, d) / 86400000) + 719163; }
export function staysPos(iso, half) { const [y, m, d] = iso.split('-').map(Number); return staysOrdinal(y, m, d) * 2 + half; }
export function staysAddDays(iso, n) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
/* «сегодня» — по часам объекта (APP_TZ сервера), как Табель: todayISO() из core.js */
export function staysToday() { return todayISO(); }
/* границы общего месяца разделов */
export function staysMonthRange() {
  const mm = String(state.month).padStart(2, '0');
  const days = new Date(Date.UTC(state.year, state.month, 0)).getUTCDate();
  return { first: `${state.year}-${mm}-01`, last: `${state.year}-${mm}-${String(days).padStart(2, '0')}` };
}
/* ◀ ▶ — как Табель; «Сегодня» — текущий месяц, докрутка и подсветка дня */
function shiftMonth(delta, rerender) {
  let m = state.month + delta, y = state.year;
  if (m < 1) { m = 12; y--; } if (m > 12) { m = 1; y++; }
  state.month = m; state.year = y;
  staysState.focusDay = null;     // «Сегодня» прошлого месяца не докручивает новый
  rerender();
}
function goToday(body, rerender) {
  const today = staysToday();
  const [y, m] = today.split('-').map(Number);
  staysState.focusDay = today;
  const ready = $(`.sb-grid:not(.hidden) .sb-head [data-day="${today}"]`, body);
  if (y === state.year && m === state.month && ready) staysFocusDay(body);
  else { state.year = y; state.month = m; rerender(); }
}
/* шаблон навигации по месяцам — для видов на шаблонах; body — контейнер вкладки (докрутка к дню) */
export const staysMonthNavView = (body, rerender) => html`
    ${periodNav('sm', `${MONTHS[state.month - 1]} ${state.year}`, delta => shiftMonth(delta, rerender))}
    <button class="btn btn-sm" id="sm-today" title="Текущий месяц и колонка сегодняшнего дня" @click=${() => goToday(body, rerender)}>Сегодня</button>`;
/* докрутка сетки к колонке staysState.focusDay и подсветка (как scrollTabelToToday) */
export function staysFocusDay(body) {
  const day = staysState.focusDay;
  if (!day) return;
  staysState.focusDay = null;
  const grid = $('.sb-grid', body);
  const cell = grid && grid.querySelector(`.sb-head [data-day="${day}"]`);
  if (!cell) { toast('День не входит в открытый месяц', 'warn'); return; }
  /* позиция колонки в прокручиваемой сетке (offsetParent у разных видов разный); колонка
     объекта закреплена слева — середина видимой части без неё */
  const unitCol = cell.closest('.sb-head')?.firstElementChild?.clientWidth || 0;
  const x = cell.getBoundingClientRect().left - grid.getBoundingClientRect().left + grid.scrollLeft;
  grid.scrollTo({ left: Math.max(0, x - unitCol - (grid.clientWidth - unitCol) / 2 + cell.clientWidth / 2),
    behavior: scrollBehavior() });
  const toolbar = $('.sb-units-toolbar', body);
  if (toolbar && matchMedia('(max-width: 860px)').matches) {
    const viewport = grid.closest('.content');
    const top = viewport.getBoundingClientRect().top + toolbar.offsetHeight;
    viewport.scrollTop += grid.getBoundingClientRect().top - top;
  }
  cell.classList.add('flash-today');
  setTimeout(() => cell.classList.remove('flash-today'), 1800);
}

document.addEventListener('pointerdown', event => {
  const menu = $('#view-stays.active .sb-exports[open]');
  if (menu && !menu.contains(event.target)) menu.open = false;
});
/* измерения фонда (§7) — повторяемые параметры; общие для шахматки, «Загрузки» и табло */
export function staysFundParams(p) {
  const f = staysState.filters;
  f.group_ids.forEach(v => p.append('group_ids', v));
  f.category_ids.forEach(v => p.append('category_ids', v));
  f.flag_ids.forEach(v => p.append('flag_ids', v));
  f.kind_ids.forEach(v => p.append('kind_ids', v));
  return p;
}
/* фильтры по гостям: «◆ Особый гость», VIP-код (или), поиск */
export function staysPeopleParams(p, f) {
  if (f.special) p.set('special', '1');
  f.vip_code_ids.forEach(v => p.append('vip_code_ids', v));
  if (f.q.trim()) p.set('q', f.q.trim());
}
/* вес места/нагрузка: один знак, запятая («5,5») */
export function staysWeight(n) { return Number(n).toFixed(1).replace('.', ','); }
/* панель фильтров вида шаблоном: изменение — новые фильтры и перерисовка вида */
export const staysFilterView = (fund, rerender, opts) => filterPanelTemplate(fund, staysState.filters,
  f => { staysState.filters = f; rerender(); }, opts);

/* Справочники модуля + фонд на сегодня (категории, узлы, объекты — версиями с даты, GET /fund/snapshot) */
let fundRefresh = null;
let cachedFund = null;

export function invalidateStaysFund() {
  fundRefresh = null;
  cachedFund = null;
}

export async function staysFund(force = false) {
  if (!force && fundRefresh && authContextIsCurrent(fundRefresh.auth)) return fundRefresh.promise;
  if (!force && cachedFund && authContextIsCurrent(cachedFund.auth)) return cachedFund.data;

  const refresh = {
    auth: authContextSnapshot(),
    promise: Promise.all([api('/api/stays/fund', { silent: true }),
      api('/api/stays/fund/snapshot?date=' + staysToday(), { silent: true })]).then(([dicts, snap]) => {
      const groups = Object.fromEntries(snap.groups.map(g => [g.id, g]));
      return { ...dicts, categories: snap.categories, groups: snap.groups, flags: snap.flags, kinds: snap.kinds,
        /* объект снимка есть в фонде дня — «активен»; путь узла названиями — для подписи */
        units: snap.units.map(u => ({ ...u, active: true, group: u.path.map(id => groups[id]?.title || '').join(' / ') })) };
    }),
  };
  fundRefresh = refresh;
  try {
    const fund = await refresh.promise;
    if (fundRefresh === refresh && authContextIsCurrent(refresh.auth)) cachedFund = { auth: refresh.auth, data: fund };
    return fund;
  } finally {
    if (fundRefresh === refresh) fundRefresh = null;
  }
}

export function openTodayDayBoard() {
  if (!can('stays.view')) return;
  staysState.nextDayBoard = true;
  navigate('stays');
}

function restoreStaysEntry() {
  const before = staysState.shortcutReturn;
  if (!before) return;
  staysState.tab = before.tab;
  boardState.day = before.day;
  boardState.tab = before.dayTab;
  staysState.shortcutReturn = null;
}

function enterStays() {
  const fromToday = staysState.nextDayBoard;
  const familyReturnFocus = staysState.familyReturnFocus;
  staysState.nextDayBoard = false;
  staysState.familyReturnFocus = null;
  if (state.view !== 'stays') return;
  const focusBefore = document.activeElement;
  if (fromToday) {
    staysState.shortcutReturn ||= { tab: staysState.tab, day: boardState.day, dayTab: boardState.tab };
    staysState.tab = 'day';
    boardState.day = null;
    boardState.tab = 'arrivals';
  } else if (!familyReturnFocus) restoreStaysEntry();
  const loading = loadStays();
  if (familyReturnFocus) familyReturnFocus()?.focus();
  if (fromToday && state.view === 'stays' && staysState.tab === 'day'
      && (document.activeElement === focusBefore || document.activeElement === document.body)) {
    $('#view-stays [data-stab="day"]')?.focus();
  }
  return loading;
}

export async function loadStays() {
  const host = $('#view-stays');
  render(html`
    <div class="page-head sb-page-head"><h2>Шахматка</h2>
      <div class="spacer"></div>
      <div class="sb-page-actions">${guestFindView()}
        ${staysState.tab === 'units' && can('stays.edit') ? html`<button type="button" class="btn btn-sm btn-primary hide-mobile"
          id="sb-new" @click=${() => openReservationForm(null, { onSaved: () => {
            if (state.view === 'stays' && staysState.tab === 'units') renderUnitsBoard($('#stays-body', host));
          } })}>+ Бронь</button>` : nothing}
      </div>
    </div>
    <div class="layer-tabs sb-view-tabs" role="group" aria-label="Режим шахматки">${STAYS_TABS.filter(staysTabAllowed).map(([id, t]) => html`<button
      class="btn btn-sm" data-stab=${id} aria-pressed=${staysState.tab === id}
      @click=${() => {
        if (id !== staysState.tab) restoreStaysEntry();
        staysState.tab = id;
        loadStays();
      }}>${t}</button>`)}</div>
    <div id="stays-body"></div>`, mount(host));
  const body = $('#stays-body', host);
  // Вкладки переиспользуют один #stays-body: инвалидируем async-render прежней вкладки
  // до ожидания фонда, иначе её запоздавший ответ мог вернуть действия поверх скелетона новой.
  loadGenerationFor(body);
  const loadGen = String((Number(body.dataset.staysLoadGen) || 0) + 1);
  body.dataset.staysLoadGen = loadGen;
  const fresh = () => body.dataset.staysLoadGen === loadGen;
  const tab = staysState.tab;
  render(dataState('loading', 'Загружаем шахматку…'), mount(body));
  try {
    if (tab === 'units') {
      await renderUnitsBoard(body, { refreshFund: true });
      return;
    }
    await staysFund(true);          // фонд меняют в Настройках — при каждом открытии раздела заново
    if (!fresh() || tab !== staysState.tab) return;
    await staysTabRender(tab)(body);
  } catch {
    if (!fresh() || tab !== staysState.tab || state.view !== 'stays') return;
    render(dataState('error', 'Шахматка не загрузилась. Проверьте связь и повторите.',
      html`<button class="btn btn-sm" @click=${async event => {
        const restore = document.activeElement === event.currentTarget;
        await loadStays();
        if (restore && document.activeElement === document.body && state.view === 'stays') {
          $('button[data-stab="' + staysState.tab + '"]', host)?.focus();
        }
      }}>Повторить</button>`), mount(body));
  }
}
/* «Батлеры» и «Брони» — с уровня «с фамилиями» */
export function staysTabAllowed([id]) {
  return (id !== 'butlers' && id !== 'bookings') || can('stays.view');
}
/* Значение из STAYS_TABS. Вкладка units уже отрисована отдельно в loadStays. */
function staysTabRender(tab) {
  return { butlers: renderButlersBoard, day: renderDayBoard,
    occupancy: renderOccupancyGrid, bookings: renderBookings, blocks: renderBlocksTab, ooo: renderOooTab }[tab];
}

function guestFindView() {
  const full = can('stays.guests');
  if (!full && !(can('stays.mine_guest_edit') && state.user?.employee_id != null)) return nothing;
  return html`<button type="button" class="btn btn-sm" id="sb-find-guest" aria-haspopup="dialog"
    @click=${() => openGuestLookup(full)}>Найти гостя</button>`;
}

function openGuestLookup(full) {
  const auth = authContextSnapshot();
  const sameBoard = () => state.view === 'stays' && authContextIsCurrent(auth);
  const returnFocusTo = () => sameBoard() ? $('#view-stays #sb-find-guest') : null;
  const returnFromFamily = () => {
    if (!authContextIsCurrent(auth)) return;
    staysState.familyReturnFocus = returnFocusTo;
    navigate('stays');
  };
  openModal({
    title: 'Найти гостя', returnFocusTo,
    subtitle: full ? '' : 'Поиск среди гостей, которых вы ведёте',
    body: html`<form id="guest-lookup-form">
      <label class="field"><span>Гость</span><input type="search" id="sg-q"
        placeholder=${full ? 'ФИО, телефон или дата рождения' : 'Фамилия и имя'}></label>
    </form>
    <div class="guest-lookup-results" data-sg-res></div>`,
    onMount(dialog) {
      const input = $('#sg-q', dialog);
      const results = $('[data-sg-res]', dialog);
      let generation = 0, timer;
      const current = request => request === generation && input.isConnected && sameBoard();
      const prompt = html`<p class="muted">Введите хотя бы два символа.</p>`;

      const retry = () => {
        input.focus();
        schedule(true);
      };
      const read = async (needle, request) => {
        if (!current(request)) return;
        try {
          const found = await api(`/api/stays/guests?details=1&q=${encodeURIComponent(needle)}${full ? '' : '&mine=1'}`, { silent: true });
          if (!current(request)) return;
          if (!Array.isArray(found)) throw new Error('Не удалось прочитать результаты поиска');
          render(found.length ? found.map(guest => html`
            <button type="button" class="btn btn-ghost guest-pick-button" data-sg-guest=${guest.id}
              @click=${() => openResult(guest.id)}>${guestPickContent(guest)}</button>`)
            : dataState('filtered', 'Гостей не найдено'), results);
        } catch {
          if (current(request)) render(dataState('error', 'Поиск не загрузился.',
            html`<button type="button" class="btn btn-sm" @click=${retry}>Повторить</button>`), results);
        }
      };
      function schedule(immediate = false) {
        clearTimeout(timer);
        const request = ++generation;
        const needle = input.value.trim();
        if (needle.length < 2) { render(prompt, results); return; }
        render(dataState('loading', 'Ищем гостя…'), results);
        if (immediate) read(needle, request);
        else timer = setTimeout(() => read(needle, request), 300);
      }
      async function openResult(id) {
        let cardOpened = false;
        const request = generation;
        input.focus();
        // Кнопки выбора удаляются до первого await, новый поиск меняет generation.
        render(dataState('loading', 'Открываем карточку гостя…'), results);
        try {
          const drawer = await openGuestCard(Number(id), () => loadStays(), {
            onOpenFamily: guest => openBoardFamily(guest, { onBack: returnFromFamily }), returnFocusTo, silent: true,
            isCurrent: () => cardOpened ? sameBoard() : current(request) && !input.closest('[inert]'),
          });
          if (drawer && current(request)) {
            cardOpened = true;
            closeModal();
          } else if (current(request)) schedule(true);
        } catch {
          if (current(request)) render(dataState('error', 'Карточка гостя не открылась.',
            html`<button type="button" class="btn btn-sm" @click=${retry}>Вернуться к результатам</button>`), results);
        }
      }
      input.oninput = () => schedule();
      $('#guest-lookup-form', dialog).onsubmit = event => { event.preventDefault(); schedule(true); };
      render(prompt, results);
      input.focus();
    },
  });
}

async function loadMyStays() {
  await renderMine();
}

/* ─────────────── Шахматка объектов ─────────────── */
export function staysBoardParams() {
  const f = staysState.filters;
  const { first, last } = staysMonthRange();
  const p = staysFundParams(new URLSearchParams({ first, last }));
  if (f.escorted) p.set('escorted', '1');
  staysPeopleParams(p, f);
  return p;
}

/* заголовок колонок дня — общий для видов месяца: data-day, «сегодня», выходные */
const weekdayOf = d => new Date(d + 'T12:00:00Z').getUTCDay();
export const staysDayHeadView = (d, today) => {
  const wd = weekdayOf(d);
  return html`<div data-day=${d} class="${d === today ? 'today' : ''}${wd === 0 || wd === 6 ? ' we' : ''}">${Number(d.slice(8))}<small>${WD_SHORT[(wd + 6) % 7]}</small></div>`;
};

/* цвет в style — только #RGB / #RRGGBB(AA): иначе текст цвета дописал бы CSS в атрибут */
export function staysColor(c) { return /^#[0-9a-f]{3,8}$/i.test(c || '') ? c : '#999'; }

/* «4003 → 4103 с 15.11» — смена обозначения и категории внутри месяца (§6) */
export function staysRowChanges(u, cats) {
  const ddmm = iso => `${iso.slice(8)}.${iso.slice(5, 7)}`;
  const chain = (items, name) => items.length > 1
    ? items.map((x, i) => (i ? ` → ${name(x)} с ${ddmm(x.from)}` : name(x))).join('') : '';
  return [chain(u.labels, x => x.label), chain(u.categories, x => x.code ?? cats[x.category_id]?.code ?? '#' + x.category_id)]
    .filter(Boolean).join(' · ');
}

function barTemplate(b, base, span, names, unit) {
  const left = Math.max(0, (b.start_pos - base) / span * 100);
  const right = Math.min(100, (b.end_pos - base + 1) / span * 100);
  if (right <= 0 || left >= 100) return nothing;
  const color = names && b.label ? b.label.color : '#3b6fd8';
  const text = names
    ? html`${staysGuestMarkView(b.special)}${b.main_guest || b.number || 'бронь'}${b.vip_code ? ` · ${b.vip_code}` : ''}`
    : `занято · ${b.guests_count} гост.`;
  const tip = names ? `${b.number} · ${dateRu(b.start)}–${dateRu(b.end)}` : `${dateRu(b.start)}–${dateRu(b.end)}`;
  const cls = 'sb-bar' + (b.status === 'tentative' ? ' tentative' : '') + (b.mine ? ' sb-mine' : '');
  const style = `left:${left}%;width:${right - left}%;background:${staysColor(color)};color:${textOn(staysColor(color))}`;
  const title = b.mine ? 'Ваша бронь · ' + tip : tip;
  if (!names) return html`<div class=${cls} style=${style} title=${title}>${text}</div>`;
  const label = [
    b.main_guest || b.number || 'Бронь', b.vip_code, unit, tip,
    b.mine && 'Ваша бронь', b.special && 'Особый гость', b.status === 'tentative' && 'Предварительная бронь',
  ].filter(Boolean).join(' · ');
  return html`<button type="button" class=${cls} data-bar=${b.reservation_id}
    data-start=${b.start_pos} data-end=${b.end_pos} tabindex="-1" style=${style} title=${title}
    data-booking-key=${[b.unit_id, b.reservation_id, b.start_pos, b.end_pos].join(':')}
    aria-label=${label}>${text}</button>`;
}

const boardBookingButtons = root => $$('button.sb-bar', root);
const findBoardBooking = (grid, key) => $(`button[data-booking-key="${CSS.escape(key)}"]`, grid);
const bookingPosition = button => Number(button.dataset.start);

function nextBoardBooking(grid, current, key) {
  const row = current.closest('[data-unit-row]');
  if (key === 'ArrowLeft' || key === 'ArrowRight') {
    const bookings = boardBookingButtons(row).sort((a, b) => bookingPosition(a) - bookingPosition(b));
    return bookings[bookings.indexOf(current) + (key === 'ArrowLeft' ? -1 : 1)];
  }
  const rows = $$('[data-unit-row]', grid).filter(row => boardBookingButtons(row).length);
  const adjacent = rows[rows.indexOf(row) + (key === 'ArrowUp' ? -1 : 1)];
  if (!adjacent) return;
  const date = bookingPosition(current);
  const distance = button => Math.max(bookingPosition(button) - date, date - Number(button.dataset.end), 0);
  return boardBookingButtons(adjacent).sort((a, b) => distance(a) - distance(b) ||
    Math.abs(bookingPosition(a) - date) - Math.abs(bookingPosition(b) - date))[0];
}

/* Цвет блока — по его номеру из небольшой палитры (в БД цвета нет); полосы блока пунктиром и не
   перетаскиваются: слот блока не закреплён за объектом, объект выбирает распределение (§2, §6) */
const STAYS_BLOCK_HUES = [262, 28, 172, 330, 48, 200, 94, 8];
function blockBarTemplate(b, base, span) {
  const left = Math.max(0, (b.start_pos - base) / span * 100);
  const right = Math.min(100, (b.end_pos - base + 1) / span * 100);
  if (right <= 0 || left >= 100) return nothing;
  const hue = STAYS_BLOCK_HUES[b.block_id % STAYS_BLOCK_HUES.length];
  return html`<div class="sb-block" data-block=${b.block_id} data-slot=${b.slot} draggable="false"
    style=${`left:${left}%;width:${right - left}%;--bh:${hue}`} title=${(b.title || 'Блок') + ' · ' + dateRu(b.start) + '–' + dateRu(b.end)}>${b.title || 'Блок'}</div>`;
}

function showBoardBooking(grid, booking) {
  booking.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  const viewport = grid.closest('.content');
  const toolbar = $('.sb-units-toolbar, .sb-toolbar:not(.sf-bar, .sf-panel)', grid.parentElement);
  const tabbar = $('#tabbar');
  const bounds = viewport.getBoundingClientRect();
  const top = Math.max(bounds.top, toolbar.getBoundingClientRect().bottom);
  const bottom = tabbar.getClientRects().length
    ? Math.min(bounds.bottom, tabbar.getBoundingClientRect().top)
    : bounds.bottom;
  const strip = booking.getBoundingClientRect();
  if (strip.top < top) viewport.scrollTop += strip.top - top;
  else if (strip.bottom > bottom) viewport.scrollTop += strip.bottom - bottom;
}

function showBoardFeedback(body, status, hideData = false) {
  const feedback = $('#sb-feedback', body);
  if (hideData) $$('[data-sb-data]', body).forEach(element => element.classList.add('hidden'));
  render(status, mount(feedback || body));
}

async function renderUnitsBoard(body, { retry = false, refreshFund = false } = {}) {
  /* ◀ ▶ и фильтры меняются подряд: запоздавший ответ перерисовал бы экран прежним месяцем
     (как Табель, PR #95) — поколение у контейнера вкладки (core.js) */
  const fresh = loadGenerationFor(body);
  const current = () => fresh() && body.isConnected && state.view === 'stays' && staysState.tab === 'units';
  const setExportDisabled = disabled => {
    for (const action of $$('[data-sb-export]', body)) action.disabled = disabled;
  };
  const disablePrint = () => setExportDisabled(true);
  disablePrint();
  const filters = staysState.filters;
  const monthLabel = `${MONTHS[state.month - 1]} ${state.year}`;
  const periodLabel = $('#sm-label', body);
  if (periodLabel) periodLabel.textContent = monthLabel;
  const boardParams = staysBoardParams();
  const filtered = [...boardParams.keys()].some(name => name !== 'first' && name !== 'last');
  const retryState = waiting => dataState('error', waiting ? 'Загружаем шахматку…'
    : `Шахматка не загрузилась за ${monthLabel}. Проверьте связь и повторите.`,
  html`<button class="btn btn-sm" id="sb-retry" aria-disabled=${waiting}
    @click=${() => { if (!waiting) renderUnitsBoard(body, { retry: true, refreshFund }); }}>Повторить</button>`);
  showBoardFeedback(body, retry ? retryState(true) : dataState('loading', 'Загружаем шахматку…'));
  let fund, data;
  try {
    [fund, data] = await Promise.all([staysFund(refreshFund), api('/api/stays/board/units?' + boardParams, { silent: true })]);
    if (!data?.days?.length || !['days', 'units', 'bars', 'holds', 'blocks', 'warnings'].every(key => Array.isArray(data[key]))) {
      throw new Error('Не удалось прочитать данные шахматки');
    }
  } catch {
    if (current()) showBoardFeedback(body, retryState(false), true);
    return;
  }
  if (!current()) return;
  const restore = retry && document.activeElement?.id === 'sb-retry';
  const feedback = $('#sb-feedback', body);
  if (feedback) render(nothing, mount(feedback));
  $$('[data-sb-data].hidden', body).forEach(element => element.classList.remove('hidden'));
  const names = data.visibility !== 'occupancy';
  const byUnit = {};
  data.bars.forEach(b => { (byUnit[b.unit_id ?? 'none'] ||= []).push(b); });
  const holdsBy = {};
  data.holds.forEach(h => { (holdsBy[h.unit_id] ||= []).push(h); });
  const blocksBy = {};
  data.blocks.forEach(b => { (blocksBy[b.unit_id] ||= []).push(b); });
  const rerender = () => renderUnitsBoard(body);
  const reset = () => {
    $('#sf-reset', body)?.click();
    ($('#sf-q', body) || $('#sm-label', body))?.focus();
  };
  const resetSearch = () => {
    const search = $('#sf-q', body);
    search.value = '';
    search.dispatchEvent(new Event('input'));
    search.focus();
  };
  const resultState = () => {
    if (!data.units.length) {
      return filtered ? dataState('filtered', 'Объектов по фильтру нет',
        html`<button class="btn btn-sm" @click=${reset}>Сбросить фильтры</button>`)
        : dataState('empty', 'Нет объектов в этом месяце');
    }
    if (names && filters.q.trim() && !data.bars.length) {
      return dataState('filtered', 'Броней по поиску нет',
        html`<button class="btn btn-sm" @click=${resetSearch}>Очистить поиск</button>`);
    }
    return nothing;
  };
  const st = staysState.sort;
  const canPrint = () => fresh() && (!names || $('#sf-q', body)?.value.trim() === filters.q.trim());
  const gridFocus = (grid, booking) => {
    const previous = $('button.sb-bar[tabindex="0"]', grid);
    if (previous && previous !== booking) previous.tabIndex = -1;
    if (booking) booking.tabIndex = 0;
    grid.tabIndex = booking ? -1 : 0;
  };
  const draw = () => {
    const previous = $('.sb-grid button.sb-bar[tabindex="0"]', body);
    const bookingKey = previous?.dataset.bookingKey;
    const hadFocus = !!previous && document.activeElement === previous;
    render(unitsTemplate(), mount(body));
    const grid = $('.sb-grid', body);
    const booking = (bookingKey && findBoardBooking(grid, bookingKey)) || boardBookingButtons(grid)[0];
    gridFocus(grid, booking);
    if (hadFocus && document.activeElement !== (booking || grid)) (booking || grid).focus();
    setExportDisabled(!canPrint());
  };
  const gridKey = event => {
    const current = event.target.closest('button.sb-bar');
    if (!current || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    nextBoardBooking(event.currentTarget, current, event.key)?.focus();
  };
  const onGridFocus = event => {
    const booking = event.target.closest('button.sb-bar');
    if (!booking) return;
    gridFocus(event.currentTarget, booking);
    showBoardBooking(event.currentTarget, booking);
  };
  const exportPath = (format, forPrint = false) => {
    const params = new URLSearchParams(boardParams);
    if (!names || format === 'xlsx' && !can('stays.export')) {
      for (const key of ['q', 'special', 'vip_code_ids']) params.delete(key);
    }
    params.set('format', format);
    if (forPrint) params.set('for_print', 'true');
    return '/api/stays/board/units/export?' + params;
  };
  const exportFilename = format => `shakhmatka_${boardParams.get('first').slice(0, 7)}.${format}`;
  const downloadBoard = format => {
    if (canPrint()) downloadBlob(exportPath(format), exportFilename(format));
  };
  const printBoard = () => {
    if (!canPrint()) return;
    return previewStaysPdf(exportPath('pdf', true), exportFilename('pdf'), canPrint, () =>
      printStaysBoard({ ...data, units: staysSortRows(data.units, st, fund) }, fund, filters,
        data.visibility, monthLabel));
  };
  const xlsx = kind => () => {
    const { first, last } = staysMonthRange();
    downloadBlob('/api/stays/export?' + new URLSearchParams({ first, last, kind }), `shakhmatka_${kind}_${first}.xlsx`);
  };
  /* сетка — одним обработчиком: строк до 440, и они перерисовываются при сортировке */
  let openCardGeneration = 0;
  const gridClick = e => {
    const sec = e.target.closest('[data-sec]');
    if (sec) {
      staysState.collapsed[sec.dataset.sec] = sec.dataset.open === '1';
      draw();
      return;
    }
    /* слот блока — карточка блока (сетка, разложено, нехватка); полоса не перетаскивается */
    const blk = e.target.closest('[data-block]');
    if (blk) { openBlockCard(Number(blk.dataset.block), rerender); return; }
    const bar = e.target.closest('[data-bar]');
    if (bar) {
      const generation = ++openCardGeneration;
      const key = bar.dataset.bookingKey;
      const returnFocusTo = () => findBoardBooking(body, key);
      const isCurrent = () => generation === openCardGeneration && fresh() && returnFocusTo() &&
        state.view === 'stays' && staysState.tab === 'units';
      openReservationCard(Number(bar.dataset.bar), rerender, { isCurrent, returnFocusTo })
        .catch(error => { if (isCurrent()) toast(error.message, 'err'); });
      return;
    }
    if (!can('stays.edit')) return;
    /* блок / OOO: клик по объекту — новый, по полосе блока — правка или удаление */
    const hold = e.target.closest('[data-hold]');
    if (hold) { openOooForm(data.holds.find(h => h.id === Number(hold.dataset.hold)), rerender); return; }
    const unit = e.target.closest('.sb-unit');
    const row = unit && unit.closest('[data-unit-row]');
    if (row) openOooForm({ unit_id: Number(row.dataset.unitRow) }, rerender);
  };
  const sorting = () => html`
      <select id="sb-sort" aria-label="Сортировка строк"
        @change=${e => { st.by = e.target.value; draw(); }}>${STAYS_SORTS.map(([v, t]) =>
        html`<option value=${v} ?selected=${v === st.by}>${t}</option>`)}</select>
      <select id="sb-dir" aria-label="Направление сортировки" @change=${e => { st.dir = e.target.value; draw(); }}>
        <option value="asc" ?selected=${st.dir === 'asc'}>↑</option><option value="desc" ?selected=${st.dir === 'desc'}>↓</option></select>
      <label class="chk"><input type="checkbox" id="sb-grouped" .checked=${st.grouped}
        @change=${e => { st.grouped = e.target.checked; draw(); }}> группировать по дереву</label>`;
  const exportScope = showNames => showNames ? 'с данными гостей' : 'без данных гостей';
  const closeExport = menu => {
    menu.open = false;
    $('summary', menu).focus();
  };
  const exportAction = (id, label, perform, board = false) => html`<button type="button"
    id=${id} class="btn btn-sm btn-ghost" ?data-sb-export=${board} @click=${event => {
      closeExport(event.currentTarget.closest('details'));
      perform();
    }}>${label}</button>`;
  const exportMenu = () => html`<details class="sb-exports" @focusout=${event => {
    const menu = event.currentTarget;
    if (menu.open && !menu.contains(event.relatedTarget)) menu.open = false;
  }} @keydown=${event => {
    if (event.key === 'Escape' && event.currentTarget.open) {
      event.preventDefault();
      closeExport(event.currentTarget);
    }
  }}>
    <summary class="btn btn-sm">Выгрузить</summary>
    <div class="sb-export-items">
      ${exportAction('sb-board-xlsx', 'Шахматка XLSX ' + exportScope(names && can('stays.export')), () => downloadBoard('xlsx'), true)}
      ${exportAction('sb-board-pdf', 'Шахматка PDF ' + exportScope(names), () => downloadBoard('pdf'), true)}
      ${exportAction('sb-print', 'Печать ' + exportScope(names), printBoard, true)}
      ${exportAction('sb-xlsx-anon', 'Сводка XLSX без данных гостей', xlsx('anon'))}
      ${can('stays.export') && can('stays.guests') ? exportAction('sb-xlsx-full', 'Сводка XLSX с данными гостей', xlsx('full')) : nothing}
    </div>
  </details>`;
  const unitsTemplate = () => html`
    ${staysFilterView(fund, rerender, { people: names, onSearchInput: disablePrint,
      compact: { leading: staysMonthNavView(body, rerender), trailing: exportMenu() },
      panelTools: html`<div class="sb-sort">${sorting()}</div>` })}
    <div id="sb-feedback"></div>
    <div data-sb-data>${resultState()}</div>
    ${data.warnings.length ? html`<div class="dict-banner gold" data-sb-data><span>⚠</span><span>${data.warnings.map((w, i) => html`${i ? html`<br>` : nothing}${w.text}`)}</span></div>` : nothing}
    <div class="sb-grid" data-sb-data role="group" tabindex="0" style=${`--days:${data.days.length}`} aria-label="Шахматка объектов"
      @click=${gridClick} @keydown=${gridKey} @focusin=${onGridFocus}>${gridTemplate(data, fund, byUnit, holdsBy, blocksBy, names)}</div>
    ${(byUnit.none || []).length ? html`<div class="panel" data-sb-data><h3 class="panel-title">Не распределено</h3>${byUnit.none.map(b => {
      const label = html`${b.overbooked ? html`<span class="badge danger">овербукинг</span> ` : nothing}${names ? (b.number + ' · ' + (b.main_guest || '')) : 'бронь'} · ${dateRu(b.start)}–${dateRu(b.end)}`;
      return html`<div class="sb-unassigned${b.overbooked ? ' overbooked' : ''}" data-bar=${b.reservation_id}>
        ${names ? html`<button type="button" class="inline-action" @click=${() => openReservationCard(b.reservation_id, rerender)}>${label}</button>` : label}</div>`;
    })}</div>` : nothing}
    ${can('stays.edit') ? html`<button class="fab only-mobile" id="sb-new-fab" aria-label="Новая бронь" title="Новая бронь"
      @click=${() => openReservationForm(null, { onSaved: rerender })}>+</button>` : nothing}`;
  draw();
  staysFocusDay(body);
  if (restore) $('#sm-label', body)?.focus();
}

/* Разделы дерева: по умолчанию развёрнут корневой раздел, где есть категория вида с
   «раскрывать» (справочник видов, §1 дополнения: виллы развёрнуты, корпус свёрнут), вложенные —
   развёрнуты; выбор пользователя — staysState.collapsed. Строки свёрнутого раздела в DOM не рисуются. */
function gridTemplate(data, fund, byUnit, holdsBy, blocksBy, names) {
  const days = data.days;
  const n = days.length;
  const base = staysPos(days[0], 0);
  const span = n * 2;
  const dayIdx = Object.fromEntries(days.map((d, i) => [d, i]));
  const cats = Object.fromEntries(fund.categories.map(c => [c.id, c]));
  const groups = Object.fromEntries(fund.groups.map(g => [g.id, g]));
  const flags = Object.fromEntries(fund.flags.map(f => [f.id, f]));
  const expanded = new Set(fund.kinds.filter(k => k.expanded).map(k => k.id));
  const st = staysState.sort;
  const rows = staysSortRows(data.units, st, fund);
  const pathOf = u => (u.group_path.length ? u.group_path.map(String) : ['none']);
  const groupCounts = {};
  const expandedRoots = new Set();
  for (const u of rows) {
    const path = pathOf(u);
    for (const key of path) groupCounts[key] = (groupCounts[key] || 0) + 1;
    const root = path[0];
    if (!expandedRoots.has(root) && u.categories.some(c => expanded.has(cats[c.category_id]?.kind_id))) {
      expandedRoots.add(root);
    }
  }
  const open = (key, depth) => {
    if (key in staysState.collapsed) return !staysState.collapsed[key];
    return depth > 0 || expandedRoots.has(key);
  };
  const title = (u, i) => (u.group_path.length ? groups[u.group_path[i]]?.title || u.group.split(' / ')[i] || '#' + u.group_path[i] : 'Без группы');
  const pct = (a, b) => `left:${a / n * 100}%;width:${(b - a + 1) / n * 100}%`;
  const OFF = { absent: 'нет в фонде', filtered: 'вне фильтра' };
  const rowTemplate = u => {
    const changes = staysRowChanges(u, cats);
    return html`<div class="sb-row" data-unit-row=${u.unit_id} data-root=${pathOf(u)[0]} data-load=${u.load}>
      <div class="sb-unit"><b>${u.label}</b><small>${u.category}${u.floor ? ' · эт. ' + u.floor : ''}
        ${u.flags.map(id => html`<span class="sb-flag" style=${`background:${staysColor(flags[id]?.color)}`} title=${flags[id]?.title || ''}></span>`)}</small>
        ${changes ? html`<small class="sb-change">${changes}</small>` : nothing}</div>
      <div class="sb-track">
        ${u.off.map(([a, b, why]) => html`<div class="sb-off ${why}" data-from=${a} data-to=${b}
          style=${pct(dayIdx[a], dayIdx[b])} title=${OFF[why] || why}></div>`)}
        ${(holdsBy[u.unit_id] || []).map(h => {
          const l = Math.max(0, (h.start_pos - base) / span * 100), r = Math.min(100, (h.end_pos - base + 1) / span * 100);
          const tip = `OOO · ${dateRu(h.start)} ${h.start_half === 'AM' ? 'с утра' : 'с вечера'} – ${dateRu(h.end)} ${h.end_half === 'PM' ? 'до вечера' : 'до утра'}`;
          return html`<div class="sb-hold ${h.kind}" data-hold=${h.id} style=${`left:${l}%;width:${r - l}%`} title=${tip + (h.title ? ' · ' + h.title : '')}>${h.title || 'OOO'}</div>`;
        })}
        ${(blocksBy[u.unit_id] || []).map(b => blockBarTemplate(b, base, span))}
        ${(byUnit[u.unit_id] || []).map(b => barTemplate(b, base, span, names, u.label))}
      </div></div>`;
  };
  const out = [];
  let prev = [];
  rows.forEach(u => {
    const path = pathOf(u);
    if (st.grouped) {
      let i = 0;
      while (i < prev.length && i < path.length && prev[i] === path[i]) i++;
      for (let k = i; k < path.length; k++) {
        if (path.slice(0, k).some((key, d) => !open(key, d))) break;
        const isOpen = open(path[k], k);
        out.push(html`<div class="sb-sec" data-sec=${path[k]} data-open=${isOpen ? 1 : 0} style=${`--depth:${k}`}>
          <span>${isOpen ? '▾' : '▸'} ${title(u, k)}</span><small>${groupCounts[path[k]]}</small></div>`);
      }
      prev = path;
      if (!path.every((key, d) => open(key, d))) return;
    }
    out.push(rowTemplate(u));
  });
  const today = staysToday();
  return html`<div class="sb-row sb-head"><div class="sb-unit">Объект</div><div class="sb-track sb-days">${days.map(d => staysDayHeadView(d, today))}</div></div>
    ${out}`;
}

/* «сопровождение: отказался», «требуется — отмечено вручную», «нужен — узел Винные виллы, …» (§2, §4.1) */
function staysEscortTitle(card) {
  const e = card.escort || {};
  if (card.escort_mode === 'declined') return 'отказался';
  if (!e.required_nights) return 'не нужно';
  return `нужно${e.reasons?.length ? ' — ' + e.reasons.join(', ') : ''}`;
}

/* ─────────────── Карточка брони ─────────────── */
function bindReservationEditor(dialog, rid, openEditor, openTransfer) {
  const edit = $('#rc-edit', dialog);
  if (!edit) return;
  const transfers = $$('[data-move-seg]', dialog);
  const actions = [edit, ...transfers, ...$$('#rc-group, #rc-status', dialog)];
  const status = $('#rc-editor', dialog);
  const source = dialog.firstElementChild;
  const current = () => source.isConnected && !source.closest('[inert]');
  let editor, timer;
  let opening = false, revision = 0;
  const update = () => {
    const focusedAction = actions.includes(document.activeElement);
    actions.forEach(button => { button.disabled = !!editor; });
    status.textContent = editor ? `Бронь редактирует ${editor}. Карточка доступна для просмотра.` : '';
    if (editor && focusedAction) status.focus({ preventScroll: true });
  };
  const refresh = async () => {
    const started = ++revision;
    try {
      const { editor: owner } = await api(reservationEditLeasePath(rid), { silent: true });
      if (started === revision) editor = owner;
    } catch { /* При сбое сохраняем последнее известное состояние; вход в правку проверит сервер. */ }
    if (started !== revision || !source.isConnected) return;
    update();
    if (editor) timer = setTimeout(refresh, 3_000);
  };
  const open = async action => {
    if (editor || opening) return;
    opening = true;
    revision++;
    try {
      await action(current);
    } catch (error) {
      if (!current()) return;
      if (error.payload?.edit_lease) {
        editor = error.payload.editor;
      } else toast(error.message, 'err');
    } finally {
      opening = false;
      if (source.isConnected) {
        update();
        void refresh();
      }
    }
  };
  edit.onclick = () => open(openEditor);
  transfers.forEach(button => {
    button.onclick = () => open(isCurrent => openTransfer(Number(button.dataset.moveSeg), isCurrent));
  });
  void refresh();
  return () => clearTimeout(timer);
}

const reservationEditorStatus = () => html`<div id="rc-editor" class="muted" role="status" tabindex="-1"></div>`;

export function openOwnReservationCard(r, { returnFocusTo, detail, onChanged } = {}) {
  const edit = !!onChanged && (can('stays.edit') || can('stays.mine_res_edit'));
  let stopWatching;
  openModal({
    title: `Бронь ${r.number || '#' + r.reservation_id}`,
    subtitle: `${r.unit || 'Без объекта'} · ${dateRu(r.check_in)}–${dateRu(r.check_out)}`,
    returnFocusTo,
    onClose: () => stopWatching?.(),
    body: html`${edit ? reservationEditorStatus() : nothing}<p>${r.guests.map(guest => guest.name).join(', ') || 'Состав гостей пока не указан'}</p>
      ${detail ? html`<p>${detail}</p>` : nothing}`,
    footer: edit ? html`<button type="button" id="rc-edit" class="btn btn-primary">Изменить</button>` : nothing,
    onMount(dialog) {
      stopWatching = bindReservationEditor(dialog, r.reservation_id, isCurrent => openReservationForm(r.reservation_id, {
        mine: !can('stays.edit'), onSaved: onChanged, isCurrent,
      }));
    },
  });
}

export async function openReservationCard(rid, onChanged, { isCurrent = () => true, returnFocusTo, silent = false } = {}) {
  const [card, history] = await Promise.all([
    api(`/api/stays/reservations/${rid}/card`, { silent }), api(`/api/stays/reservations/${rid}/history`, { silent })]);
  if (!isCurrent()) return;
  const role = { main: 'главный', guest: 'проживает' };
  /* батлер в своей брони (card.mine): карточки гостей (stays.mine) и «Изменить» (stays.mine_res_edit) —
     как в «Моих гостях»; назначения, статус и совместное проживание — только stays.edit / stays.assign */
  const guestCard = can('stays.guests') || (card.mine && can('stays.mine'));
  const fullEdit = can('stays.edit');
  const mineEdit = !fullEdit && card.mine && can('stays.mine_res_edit');
  const diffText = diff => Object.entries(diff || {}).map(([k, [a, b]], i) =>
    html`${i ? html`<br>` : nothing}${k}: ${JSON.stringify(a)} → ${JSON.stringify(b)}`);
  const relatives = relativesView;
  let stopWatching;
  openModal({
    title: `Бронь ${card.number || '#' + card.id}`, wide: true, returnFocusTo,
    subtitle: `${card.status_title} · ${dateRu(card.check_in)}–${dateRu(card.check_out)}`,
    onClose: () => stopWatching?.(),
    body: html`${fullEdit || mineEdit ? reservationEditorStatus() : nothing}
      ${card.upgrade ? html`<p><span class="badge muted">${card.upgrade}</span></p>` : nothing}
      <div class="grid-2">
        <div><h4>Объекты</h4>${card.segments.map(s => html`<div>${dateRu(s.start)}–${dateRu(s.end)}: <b>${s.unit || 'без объекта'}</b>
          ${fullEdit ? html`<button class="btn btn-sm btn-ghost" data-move-seg=${s.index}>Перенести</button>` : nothing}</div>`)}
          ${card.pref ? html`<div class="muted" data-pref-status=${card.pref.met ? 'met' : card.pref.partial ? 'partial' : card.pref.met === null ? 'none' : 'unmet'}>${card.pref.title}</div>` : nothing}</div>
        <div><h4>Гости</h4>${card.occupants.length ? card.occupants.map(o => html`<div>${staysGuestMarkView(o.special)}${o.guest}${o.role === 'main' ? staysCodeTagView(card.vip_code?.code) : nothing}
          <span class="muted">${role[o.role]} · ${dateRu(o.date_from)}–${dateRu(o.date_to)}</span>${relatives(o.relatives)}
          <button class="btn btn-sm btn-ghost" data-family=${o.guest_id}>Семья</button>
          ${guestCard ? html`<button class="btn btn-sm btn-ghost" data-guest-card=${o.guest_id}>Карточка</button>` : nothing}
          <div class="ft" data-family-box=${o.guest_id} hidden></div></div>`) : html`<span class="muted">состав не указан</span>`}</div>
      </div>
      <p data-card-escort>Сопровождение: <b>${staysEscortTitle(card)}</b>${card.vip_code
        ? ` · VIP-код ${card.vip_code.code}${card.vip_code.title ? ' — ' + card.vip_code.title : ''}${card.vip_code.archived ? ' (в архиве)' : ''}` : ''}</p>
      ${card.companions?.length ? html`<h4>Сопровождающие</h4>${card.companions.map(c => html`<div>${STAYS_COMPANION[c.kind] || c.kind} — ${c.description}</div>`)}` : nothing}
      ${card.logistics ? html`<h4>Логистика</h4>${card.logistics.length ? card.logistics.map(l => html`<div>${l.date ? dateRu(l.date) : ''} ${l.time} ${l.description}</div>`) : html`<span class="muted">нет</span>`}
        ${card.note ? html`<h4>Примечание</h4><p>${card.note}</p>` : nothing}` : nothing}
      ${taskContextAction({ kind: 'reservation', reservation_id: rid, label: 'Бронь ' + (card.number || '#' + card.id) })}
      <h4>История изменений</h4>
      <div class="sb-history">${history.length ? history.map(h => html`<div><b>${h.ts.slice(0, 16).replace('T', ' ')}</b> · ${h.actor} · ${h.title}
        <div class="muted">${diffText(h.diff)}</div></div>`) : html`<span class="muted">записей нет</span>`}</div>`,
    footer: html`<button class="btn btn-ghost" data-close>Закрыть</button>
      ${can('stays.assign') && card.status !== 'cancelled' && card.status !== 'no_show' ? html`<button class="btn" id="rc-assign">Назначить батлеров</button>` : nothing}
      ${fullEdit ? html`<button class="btn" id="rc-group">Совместное проживание…</button>
        <button class="btn" id="rc-status">Статус…</button><button class="btn btn-primary" id="rc-edit">Изменить</button>` : nothing}
      ${mineEdit ? html`<button class="btn btn-primary" id="rc-edit">Изменить</button>` : nothing}`,
    onMount(m) {
      $('[data-close]', m).onclick = closeModal;
      stopWatching = bindReservationEditor(m, rid,
        isCurrent => openReservationForm(rid, { mine: mineEdit, onSaved: onChanged, isCurrent }),
        (segment, isCurrent) => openTransferForm(rid, segment, onChanged, isCurrent));
      const assign = $('#rc-assign', m);
      if (assign) assign.onclick = () => openCoverageForm(card, onChanged);
      const st = $('#rc-status', m);
      if (st) st.onclick = () => openStatusForm(card, onChanged);
      /* гость своей брони, которого явно ведёт другой батлер, — чужой: сервер ответит 403.
         Карточка — боковая панель: модалку закрываем, иначе она (z-100) накроет её (z-90) */
      $$('[data-guest-card]', m).forEach(b => { b.onclick = () => {
        const origin = state.view;
        closeModal();
        openGuestCard(Number(b.dataset.guestCard), onChanged, {
          onOpenFamily: origin === 'stays' ? openBoardFamily : undefined, isCurrent: () => state.view === origin,
        }).catch(e => toast(e.message, 'err'));
      }; });
      /* семейное дерево гостя — только просмотр: правится в карточке гостя (§4, с уровня «с фамилиями») */
      $$('[data-family]', m).forEach(b => {
        b.onclick = () => {
          const box = $(`[data-family-box="${b.dataset.family}"]`, m);
          box.hidden = !box.hidden;
          /* загружено — только при успехе: после ошибки следующий клик запросит дерево снова */
          if (!box.hidden && box.dataset.loaded !== '1') {
            renderFamilyTree(box, Number(b.dataset.family)).then(ok => { if (ok) box.dataset.loaded = '1'; })
              .catch(() => render(html`<p role="alert">Некорректные данные семейного дерева. Откройте дерево заново.</p>`, mount(box)));
          }
        };
      });
      const grp = $('#rc-group', m);
      if (grp) grp.onclick = () => openGroupForm(card, onChanged);
    },
  });
}
