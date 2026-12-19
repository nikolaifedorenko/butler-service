/* Повторно используемые элементы списков и навигация общего месяца. */
'use strict';

import { $, closeModal, MONTHS, openModal, scrollBehavior, state, toast, WD_SHORT } from '../core.js';
import { html, nothing } from '../ui/html.js';
import { periodNav } from '../ui/period_nav.js';
import { STAYS_SPECIAL_MARK, staysToday } from './stays_values.js';
import { staysState } from './stays_state.js';

/* Направление объявляет заголовок таблицы. Стрелка внутри кнопки нужна только зрительно. */
export function staysSortHeader(list, key, title) {
  const direction = list.sort === key ? (list.dir === 'asc' ? 'ascending' : 'descending') : nothing;
  const arrow = direction === nothing ? '' : direction === 'ascending' ? ' ↑' : ' ↓';
  const button = html`<button type="button" class="inline-action">${title}<span aria-hidden="true">${arrow}</span></button>`;
  return { direction, button };
}

export const staysGuestMarkView = special => (special ? html`<span class="sb-star">${STAYS_SPECIAL_MARK}</span>` : nothing);
export const staysCodeTagView = code => (code ? html` <span class="badge muted" data-vip-code>${code}</span>` : nothing);

/* родственники среди проживающих (§4): «мать — Петрова М.» */
export const relativesView = rel => (rel?.length ? html`<div class="muted">${rel.map((x, i) => html`${i ? ', ' : ''}${x.title} — ${x.name}`)}</div>` : nothing);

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

/* заголовок колонок дня — общий для видов месяца: data-day, «сегодня», выходные */
const weekdayOf = d => new Date(d + 'T12:00:00Z').getUTCDay();
export const staysDayHeadView = (d, today) => {
  const wd = weekdayOf(d);
  return html`<div data-day=${d} class="${d === today ? 'today' : ''}${wd === 0 || wd === 6 ? ' we' : ''}">${Number(d.slice(8))}<small>${WD_SHORT[(wd + 6) % 7]}</small></div>`;
};

/* Полноэкранный просмотр сохраняет выбранный срез фонда и состояние шахматки. */
export function openHotelPlan() {
  openModal({
    title: 'План отеля',
    body: html`<section class="hotel-plan-preview">
      <h2>Будет позже</h2>
      <p>Здесь появится интерактивная схема отеля. На ней можно будет посмотреть
        этажи, расположение номеров, их планировку и занятость.</p>
      <button type="button" class="btn btn-primary" @click=${closeModal}>Вернуться назад</button>
    </section>`,
  });
}
