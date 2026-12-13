/* Карточки брони и отслеживание блокировки редактирования. */
'use strict';

import { can } from '../app.js';
import { $, $$, api, closeModal, dateRu, openModal, state, toast } from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { openBoardFamily } from './stays_family_canvas.js';
import { renderFamilyTree } from './stays_family.js';
import { reservationEditLeasePath } from './stays_edit_lease.js';
import { STAYS_COMPANION } from './stays_values.js';
import {
  openCoverageForm, openGroupForm, openGuestCard, openReservationForm, openStatusForm, openTransferForm,
} from './stays_forms.js';
import { relativesView, staysGuestMarkView, staysCodeTagView } from './stays_views.js';
import { taskContextAction } from './task_context.js';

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
