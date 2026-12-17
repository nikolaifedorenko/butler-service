'use strict';
/* ══ МОИ ОТМЕТКИ: личный кабинет сотрудника (PWA) ══
   Модуль на lit-html (ADR-0013, раздел 7). Обновление личного кабинета после операций
   с каром задаётся в обработчиках кнопок на этом экране. */
import { showSessions } from './recovery.js';
import { poll } from '../app.js';
import { registerModule } from '../registry.js';
import { CAR_BADGE, carHandoverModal, carReturnModal } from './cars.js';
import {
  $, api, authContextIsCurrent, authContextSnapshot, closeModal, confirmDialog, hhmm, hours, loadGeneration,
  loadGenerationFor, MONTHS_GEN, openModal, state, syncServerClock, toast, WD,
} from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';

registerModule({ views: { me: loadMe } });

export async function loadMe() {
  if (punchOwner === state.user) return;
  const current = currentStatusRead();
  const host = mount($('#view-me'));
  render(html`<div class="me-wrap"><div class="skel-wrap"><div class="skel-line skel-lg"></div><div class="skel-line"></div><div class="skel-line"></div></div></div>`, host);
  try {
    const status = await api('/api/punches/status');
    if (!current()) return;
    state.status = status;
    syncServerClock(status.now);
    renderMe(status);
    poll('me', loadMeSilently);
  } catch (e) {
    if (!current()) return;
    render(html`<div class="me-wrap"><div class="panel"><h3 class="panel-title">Мои отметки</h3>
      <p style="color:var(--muted);font-size:14px">К вашей учётной записи не привязан сотрудник — отметки недоступны.<br><br>${e.message}</p></div></div>`, host);
  }
}

/* кнопка «пришёл / ушёл»: пять состояний — от разрешений и смены */
function punchButton(s, nowHm) {
  const inOk = s.punch_in_allowed !== false;
  const outOk = s.punch_out_allowed !== false;
  const hint = s.punch_status_hint || 'согласованное отсутствие';
  if (s.on_shift && outOk) {
    return html`<button class="punch-btn out" id="punch-btn" @click=${e => doPunch('out', e.currentTarget)}>Ушёл с работы
      <small>нажать в ${s.planned_end ? hhmm(s.planned_end) : '—'} · сейчас ${nowHm}</small></button>`;
  }
  if (s.on_shift) {
    return html`<button class="punch-btn idle" id="punch-btn" disabled>Ушёл с работы
      <small>${hint} — отмечать уход запрещено</small></button>`;
  }
  if (!inOk) {
    return html`<button class="punch-btn idle" id="punch-btn" disabled>Пришёл на работу
      <small>${hint} — отмечать приход запрещено</small></button>`;
  }
  if (s.shift) {
    return html`<button class="punch-btn in" id="punch-btn" @click=${e => doPunch('in', e.currentTarget)}>Пришёл на работу
      <small>смена ${s.shift.start_hm}–${s.shift.end_hm} · сейчас ${nowHm}</small></button>`;
  }
  return html`<button class="punch-btn in" id="punch-btn" @click=${e => doPunch('in', e.currentTarget)}>Пришёл на работу
    <small>по Графику смены нет — часы будут учтены как переработка (коды ДЯ/ДН)</small></button>`;
}

function renderMe(s) {
  const d = new Date(s.today + 'T00:00:00Z');
  const shift = s.shift;
  const nowHm = hhmm(s.now);
  const expected = s.expected || [];
  /* #me-history и #car-strip — пустые контейнеры: их наполняют loadMyHistory и bindCarStrip
     своими render(); перерисовка страницы раз в 30 с их содержимое не стирает. */
  render(html`
  <div class="me-wrap">
    ${state.user.impersonated ? nothing : html`<button class="btn btn-sm" @click=${showSessions}>Активные сеансы</button>`}
    <div class="me-date">${WD[d.getUTCDay()]}, ${d.getUTCDate()} ${MONTHS_GEN[d.getUTCMonth()]} ${d.getUTCFullYear()} · ${nowHm}</div>

    <div class="me-shift">
      <div class="code">${shift ? (shift.source === 'manual' ? 'ручная смена' : 'смена из Табеля') : 'График'}</div>
      <div class="title">${shift ? `${shift.start_hm}–${shift.end_hm}` : 'смены нет'}</div>
      <div class="sub">${expected.length
        ? 'ожидается: ' + expected.map(x => `${x[0]}–${x[1]}`).join(', ')
        : (shift ? 'ожидается вся смена' : 'сегодня не ожидались')}</div>
    </div>

    <div class="punch-zone">${punchButton(s, nowHm)}</div>

    ${s.on_shift ? html`
    <div class="status-line"><span class="k"><span class="pulse"></span>Вы на смене с ${hhmm(s.session_start)}</span>
      <span class="v">${s.elapsed_hours != null ? hours(s.elapsed_hours) + ' ч' : '—'}</span></div>` : nothing}

    <div class="me-stats">
      <div class="me-stat"><div class="k">Часы сегодня (по отметкам)</div><div class="v">${hours(s.today_hours || 0)} ч</div></div>
      <div class="me-stat"><div class="k">Банк часов</div>
        <div class="v ${s.balance_hours >= 0 ? 'balance-pos' : 'balance-neg'}">${s.balance_hours >= 0 ? '+' : ''}${hours(s.balance_hours)}</div></div>
    </div>
    <p class="hint" style="margin-top:-4px">${s.balance_note || ''}. Точные рабочее время,
      переработки и недостача — во вкладке «Управленческий табель» у менеджера.</p>

    <div class="history">
      <h3 class="panel-title">Мои отметки</h3>
      <div id="me-history"></div>
    </div>

    <div class="panel" id="car-strip"></div>

    ${state.user.impersonated ? html`<div class="alert warn" style="margin-top:16px">
      <p style="margin:0">Демо-режим: вы смотрите интерфейс сотрудника
      <b>${state.user.name}</b>. Отметки, нажатые здесь, попадут в его табель.</p></div>` : nothing}
  </div>`, mount($('#view-me')));

  loadMyHistory(s.today);
  bindCarStrip();   // свой try/catch внутри — «Раздел недоступен»
}

/* ── полоска «Мой электрокар» в «Моих отметках»: держу / закреплён / взять свободный ── */
const carTitle = html`<h3 class="panel-title">Электрокар</h3>`;

async function bindCarStrip() {
  const host = $('#car-strip');
  if (!host.dataset.ready) render(html`${carTitle}<div class="skel-wrap"><div class="skel-line skel-lg"></div><div class="skel-line"></div><div class="skel-line"></div></div>`, host);
  try {
    const data = await api('/api/cars', { silent: true });
    const cars = data.cars || [];
    const me = data.me || {};
    const held = cars.find(c => c.id === me.held);
    const assigned = cars.find(c => c.id === me.assigned);
    const freeRec = cars.find(c => c.id === me.free_recommended);
    let body;
    if (held) {
      body = html`<div class="rule-row"><div>
          <div class="lbl">Вы держите кар №${held.number} <span class="badge ${CAR_BADGE[held.status] || 'muted'}">${held.status_title}</span></div>
          <div class="desc">место: ${held.location || '—'} · заряд: ${held.charge_title}${held.has_key ? ' · ключ у вас' : ''}</div>
        </div><div class="rule-input" style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-sm" id="cs-return" @click=${() => carReturnModal(held, () => loadMe())}>Вернул</button>
          <button class="btn btn-sm btn-ghost" id="cs-handover" @click=${() => carHandoverModal(held, () => loadMe())}>Передать</button>
        </div></div>`;
    } else if (freeRec) {
      body = html`<div class="rule-row"><div>
          <div class="lbl">Свободный кар: №${freeRec.number} · ${freeRec.location || 'место не указано'}</div>
          <div class="desc">${assigned ? `Закреплён за вами: №${assigned.number}. ` : ''}Взять кар можно, даже если он на зарядке.</div>
        </div><div class="rule-input"><button class="btn btn-sm btn-accent" id="cs-take" @click=${() => takeCar(freeRec)}>Взял кар №${freeRec.number}</button></div></div>`;
    } else {
      body = html`<div class="hint" style="margin:0">Свободных каров нет — вы ничего не держите. Актуальный парк: раздел «Электрокары».</div>`;
    }
    const note = assigned && assigned.id !== me.held
      ? html`<div class="hint">Закреплённый за вами кар №${assigned.number} сейчас ${assigned.status === 'busy' ? `у ${assigned.holder_name || 'другого'}` : assigned.status_title.toLowerCase()}</div>`
      : nothing;
    render(html`${carTitle}${body}${note}`, host);
    host.dataset.ready = '1';
  } catch {
    render(html`${carTitle}<div class="hint" style="margin:0">Раздел недоступен</div>`, host);
  }
}

async function takeCar(car) {
  try {
    await api(`/api/cars/${car.id}/take`, { method: 'POST', body: { ack_assigned: false } });
    toast(`Кар №${car.number} взят — ключ по умолчанию у вас`, 'ok');
    loadMe();
  } catch (e) {
    if (e.payload?.interception) {
      confirmDialog('Кар закреплён за другим', e.payload.message, async () => {
        try {
          await api(`/api/cars/${car.id}/take`, { method: 'POST', body: { ack_assigned: true } });
          toast(`Кар №${car.number} взят, факт записан в историю`, 'ok');
          loadMe();
        } catch (e2) { toast(e2.message, 'err'); }
      }, 'Всё равно взять', false);
    } else toast(e.message, 'err');
  }
}

function currentStatusRead() {
  const owner = state.user, started = authContextSnapshot(), fresh = loadGeneration('me-status');
  return () => owner === state.user && state.view === 'me' && fresh() && authContextIsCurrent(started);
}

async function loadMeSilently() {
  if (punchOwner === state.user) return;
  const current = currentStatusRead();
  try {
    const s = await api('/api/punches/status', { silent: true });
    if (!current()) return;
    state.status = s;
    syncServerClock(s.now);
    renderMe(s);
  } catch { /* тихо */ }
}

let punchOwner = null;
async function doPunch(kind, btn) {
  const owner = state.user, started = authContextSnapshot();
  if (!owner || punchOwner === owner || !authContextIsCurrent(started)) return;
  punchOwner = owner;
  loadGeneration('me-status');   // Ответы, запрошенные до сохранения, уже устарели.
  const current = () => owner === state.user && authContextIsCurrent(started);
  btn.disabled = true;
  try {
    const res = await api('/api/punches', { method: 'POST', body: { kind } });
    if (!current()) return;
    toast(res.message, 'ok', res.warnings || []);
    state.status = res.status;
    syncServerClock(res.status.now);
    if (state.view === 'me') {
      renderMe(res.status);
      if (res.punch?.kind === 'OUT') openOtNoteModal(res.punch.id, '', 0);
    }
  } catch (e) {
    if (current()) {
      toast(e.message, 'err');
      btn.disabled = false;
    }
  } finally {
    if (punchOwner === owner) punchOwner = null;
    if (current() && state.view === 'me') poll('me', loadMeSilently);
  }
}

export function openOtNoteModal(punchId, current, otHours) {
  openModal({
    title: 'Описание переработки',
    subtitle: otHours ? `Переработка ${hours(otHours)} ч — опишите, с кем работали и что делали` : 'Описание попадёт в табель и в выгрузку Excel',
    body: html`<label class="field"><span>Текст</span>
      <textarea id="ot-note" rows="4" maxlength="255" placeholder="Например: оставался с Ивановым, готовили зал к банкету; принимал доставку белья" .value=${current || ''}></textarea></label>`,
    footer: html`<button class="btn btn-ghost" data-skip>Позже</button>
             <button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      m.querySelector('[data-skip]').onclick = closeModal;
      m.querySelector('[data-save]').onclick = async () => {
        const note = m.querySelector('#ot-note').value.trim();
        try {
          await api(`/api/punches/${punchId}/note`, { method: 'PUT', body: { note } });
          closeModal();
          toast('Описание переработки сохранено', 'ok');
          if (state.view === 'me') loadMe();
        } catch (e) { toast(e.message, 'err'); }
      };
    },
  });
}

async function loadMyHistory(today) {
  const host = $('#me-history');
  /* учётка без сотрудника (администратор): без фильтра API вернул бы отметки ВСЕХ
     сотрудников, и они показывались бы как свои */
  if (!state.user.employee_id) {
    render(html`<div class="empty">К учётной записи не привязан сотрудник — своих отметок нет</div>`, host);
    return;
  }
  if (!host.dataset.ready) render(html`<div class="skel-wrap"><div class="skel-line skel-lg"></div><div class="skel-line"></div><div class="skel-line"></div></div>`, host);
  const d = new Date(today + 'T00:00:00Z');
  const fresh = loadGenerationFor(host), started = authContextSnapshot();
  const current = () => host.isConnected && fresh() && authContextIsCurrent(started);
  let items;
  try {
    items = await api(`/api/punches?year=${d.getUTCFullYear()}&month=${d.getUTCMonth() + 1}&employee_id=${state.user.employee_id}`);
  } catch (e) {
    if (current()) render(html`<div class="empty">Историю отметок не загрузить: ${e.message}</div>`, host);
    return;
  }
  if (!current()) return;
  host.dataset.ready = '1';
  if (!items.length) { render(html`<div class="empty">Отметок пока нет</div>`, host); return; }
  render(html`${items.slice(0, 30).map(p => {
    const day = new Date(p.ts.slice(0, 10) + 'T00:00:00Z');
    return html`<div class="history-item">
      <div class="ic ${p.kind === 'IN' ? 'in' : 'out'}">${p.kind === 'IN' ? '→' : '←'}</div>
      <div class="meta">${p.kind === 'IN' ? 'Пришёл на работу' : 'Ушёл с работы'}
        <small>${day.getUTCDate()} ${MONTHS_GEN[day.getUTCMonth()]} · ${p.source === 'manual' ? 'добавлено менеджером' : 'самостоятельно'}${p.note ? ' · ★ ' + p.note : ''}</small></div>
      ${p.kind === 'OUT'
        ? html`<button class="btn btn-sm btn-ghost note-btn" data-note=${p.id} @click=${() => openOtNoteModal(p.id, p.note || '', 0)}>★ описание</button>` : nothing}
      <div class="t">${hhmm(p.ts)}</div>
    </div>`;
  })}`, host);
}
