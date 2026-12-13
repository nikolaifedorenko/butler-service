/* ══════════════════════════════════════════════════════════════════════
   «ШАХМАТКА» — формы изменения с предпросмотром «что будет, если» (§4.6):
   кнопка «Проверить» отправляет то же тело с ?preview=1 и показывает, куда встанет
   бронь, какие чужие брони сдвинутся и какие предупреждения появятся или исчезнут;
   «Сохранить» отправляет то же тело без preview.
   Модуль на lit-html (ADR-0013, раздел 7): тела окон — шаблоны, списки форм перерисовываются
   через render(); значения из полей читаются при отправке, как и прежде.
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

import { can } from '../app.js';
import { $, $$, api, authContextIsCurrent, authContextSnapshot, closeDrawer, closeModal, dateRu, loadGenerationFor, MONTHS_GEN, openDrawer, openModal, toast } from '../core.js';
import { html, nothing, render } from '../ui/html.js';
import { checkField, fieldRow, optionView, textInput } from '../ui/form.js';
import { guestPickContent, guestPickName } from '../ui/guest_picker.js';
import { renderFamilyTree } from './stays_family.js';
import { acquireReservationEditLease } from './stays_edit_lease.js';
import { taskContextAction } from './task_context.js';
import {
  STAYS_ESCORT_MODE, STAYS_SPECIAL_MARK, staysAddDays, staysFund, staysToday, staysWeight,
} from './stays.js';

export const STAYS_ROLE = { main: 'главный', guest: 'проживает' };
const GUEST_PREFERENCE_LABELS = new Map([['allergy', 'Аллергия'], ['food', 'Питание'], ['habits', 'Привычки']]);
export const guestPreferenceLabel = key => GUEST_PREFERENCE_LABELS.get(key) || key;
export const STAYS_STATUS = { tentative: 'предварительная', confirmed: 'подтверждена', in_house: 'заселён',
  checked_out: 'выехал', cancelled: 'отменена', no_show: 'не заехал' };

export const STAYS_COMPANION = { security: 'охрана', driver: 'водитель', nanny: 'няня', pet: 'животное', other: 'другое' };
/* кем выбранный гость приходится открытому; семейные связи — «родитель» (parent), «супруг»
   (spouse, former — бывшие) и «партнёр» (partner, гражданский союз, несколько действующих
   допустимо): их подписи нужны предпросмотру объединения, правятся они в дереве
   (stays_family.js), остальное родство вычисляет сервер (§4) */
export const STAYS_LINK = { spouse: 'супруг(а)', spouse_former: 'бывший(ая) супруг(а)', partner: 'партнёр',
  partner_former: 'бывший партнёр', parent: 'ребёнок',
  relative: 'родственник', assistant: 'ассистент', security: 'охрана', driver: 'водитель', nanny: 'няня',
  colleague: 'коллега', other: 'другое' };
export const STAYS_GENDER = { '': 'не указан', m: 'мужской', f: 'женский' };
/* семейные связи правятся в дереве (stays_family.js); в «Прочих связях» карточки — остальные виды */
const STAYS_FAMILY_LINK = new Set(['spouse', 'spouse_former', 'partner', 'partner_former', 'parent']);

/* родственники среди проживающих (§4): «мать — Петрова М.» */
export const relativesView = rel => (rel?.length ? html`<div class="muted">${rel.map((x, i) => html`${i ? ', ' : ''}${x.title} — ${x.name}`)}</div>` : nothing);

/* настраиваемые поля (§3.5): элемент ввода по типу поля; attr — data-атрибут с кодом (у двух форм — свой) */
function fieldControl(f, v, attr) {
  const rf = attr === 'data-rf-field';
  if (f.kind === 'choice') {
    const options = html`<option value="">—</option>${f.choices.map(c => html`<option value=${c} ?selected=${c === v}>${c}</option>`)}`;
    return rf ? html`<select data-rf-field=${f.code}>${options}</select>` : html`<select data-gf-field=${f.code}>${options}</select>`;
  }
  if (f.kind === 'bool') {
    return rf ? html`<input type="checkbox" data-rf-field=${f.code} .checked=${!!v}>` : html`<input type="checkbox" data-gf-field=${f.code} .checked=${!!v}>`;
  }
  const type = f.kind === 'date' ? 'date' : 'text';
  return rf ? html`<input type=${type} data-rf-field=${f.code} .value=${String(v ?? '')}>`
    : html`<input type=${type} data-gf-field=${f.code} .value=${String(v ?? '')}>`;
}
const fieldInputs = (defs, values, attr) => defs.map(f => fieldRow(f.title, fieldControl(f, values?.[f.code], attr)));
function bindFieldValues(m, attr, original) {
  const controls = $$(`[${attr}]`, m);
  // Пустой список выбора может означать, что прежний вариант убрали из справочника.
  // Убираем сохранённое значение только при явной очистке поля пользователем.
  const edited = new Set();
  controls.forEach(el => el.addEventListener('input', () => edited.add(el)));
  return () => {
    const out = { ...original };
    controls.forEach(el => {
      const key = el.getAttribute(attr);
      const value = el.type === 'checkbox' ? el.checked : el.value;
      if (value !== '') out[key] = value;
      else if (edited.has(el)) delete out[key];
    });
    return out;
  };
}

/* картина «что изменится»; extra — шаблон, который форма ставит перед списком (смена VIP-кода и т. п.) */
export function renderPreview(diff, el, refused, extra) {
  const items = [];
  // новый овербукинг без права «Овербукинг»: сохранение будет отклонено (409)
  if (refused) items.push(html`<li class="sp-warn"><b>Не сохранится:</b> ${refused}</li>`);
  (diff.moved || []).forEach(m => {
    const who = m.new ? 'Новая бронь' : `Бронь ${m.number || '#' + m.reservation_id}`;
    // seg_index — сегмент; since — дата части сегмента за границей версии фонда
    const seg = (m.seg_index ? ` (сегмент ${m.seg_index + 1})` : '') + (m.since ? ` с ${dateRu(m.since)}` : '');
    items.push(html`<li>${who}${seg}: ${m.from_label || 'без объекта'} → <b>${m.to_label || 'без объекта'}</b></li>`);
  });
  (diff.warnings_added || []).forEach(w => items.push(html`<li class="sp-warn">⚠ ${w.text}</li>`));
  (diff.warnings_removed || []).forEach(w => items.push(html`<li class="sp-ok">✓ снято: ${w.text}</li>`));
  (diff.coverage_changes || []).forEach(c => items.push(html`<li>${dateRu(c.day)} · ${c.employee || ''}: ${c.gained?.length ? `+${c.gained.join(', ')}` : ''} ${c.lost?.length ? `−${c.lost.join(', ')}` : ''}</li>`));
  (diff.load_changes || []).forEach(c => items.push(html`<li class=${c.after > c.limit ? 'sp-warn' : ''}>${dateRu(c.day)} · ${c.employee || ''}: нагрузка ${staysWeight(c.before)} → ${staysWeight(c.after)} из ${staysWeight(c.limit)}</li>`));
  render(html`${extra || nothing}<div class="sp-head">Что изменится</div>${items.length ? html`<ul>${items}</ul>`
    : html`<div class="muted">Размещение и предупреждения не меняются</div>`}`, el);
}

/* одна точка для всех форм: preview → картина; save → то же тело без preview;
   extra(r) — дополнение к картине по ответу сервера */
export function previewThenSave({ url, method, body, out, extra }) {
  return {
    async preview() {
      const target = out();
      const r = await api(`${url}${url.includes('?') ? '&' : '?'}preview=1`, { method, body: body() });
      if (target?.isConnected) renderPreview(r.diff || {}, target, r.overbook_refused, extra?.(r));
      return r;
    },
    async save() { return api(url, { method, body: body() }); },
  };
}

/* подвал форм с кнопкой «Проверить» */
export const formFootView = () => html`<button class="btn btn-ghost" data-close>Отмена</button>
    <button class="btn" id="rf-preview">Проверить</button><button class="btn btn-primary" data-save>Сохранить</button>`;
function staysBindFoot(m, flow, onSaved, okText, { lease, onError } = {}) {
  $('[data-close]', m).onclick = closeModal;
  const check = $('#rf-preview', m);        // у форм без предпросмотра (новый гость) кнопки «Проверить» нет
  const save = $('[data-save]', m);
  const errorText = $('#rf-lease-error', m);
  lease?.mount(message => {
    check.disabled = save.disabled = true;
    errorText.textContent = message;
  });
  let pending = false;
  const run = action => async () => {
    if (pending) return;
    pending = true;
    try { await action(); } catch (error) {
      if (save.isConnected) {
        lease?.reportConflict(error);
        if (!onError?.(error)) toast(error.message, 'err');
      }
    } finally { pending = false; }
  };
  if (check) check.onclick = run(flow.preview);
  save.onclick = run(async () => {
    await flow.save();
    lease?.consume();
    if (!save.isConnected) return;
    closeModal();
    toast(okText);
    onSaved?.();
  });
}

/* Подвал форм OOO и блоков: «Сохранить» недоступно, пока предпросмотр говорит «не сохранится»
   (новый овербукинг без права stays.overbook) или сервер ответил 409 с этим же текстом; любая
   правка полей снимает запрет — предпросмотр устарел. done(результат) — что делать после записи
   (по умолчанию закрыть окно и обновить вид). */
export function staysBindGatedFoot(m, flow, { onSaved, okText = 'Готово', out, done }) {
  const save = $('[data-save]', m);
  const gate = text => { save.disabled = !!text; save.title = text || ''; };
  $('[data-close]', m).onclick = closeModal;
  $('#rf-preview', m).onclick = async () => {
    try { gate((await flow.preview())?.overbook_refused); } catch (e) { toast(e.message, 'err'); }
  };
  save.onclick = async () => {
    try {
      const r = await flow.save();
      toast(okText);
      if (done && save.isConnected) done(r);
      else {
        if (save.isConnected) closeModal();
        onSaved?.();
      }
    } catch (e) {
      if (e.status === 409 && e.payload?.overbook) {
        renderPreview(e.payload.diff || {}, out(), e.message);
        gate(e.message);
      }
      toast(e.message, 'err');
    }
  };
  const reset = () => gate('');
  m.addEventListener('input', reset);
  m.addEventListener('change', reset);
  return { reset };
}

/* ─────────────── Бронь ─────────────── */
async function loadReservationEditor(id, isCurrent = () => true) {
  const auth = authContextSnapshot();
  const current = () => authContextIsCurrent(auth) && isCurrent();
  const fund = await staysFund();
  if (!current()) return;
  if (!id) return { fund, r: null };
  const lease = await acquireReservationEditLease(id);
  try {
    if (current()) {
      const r = await api(`/api/stays/reservations/${id}`);
      if (current()) return { fund, r, lease };
    }
  } catch (error) {
    void lease.release();
    throw error;
  }
  void lease.release();
}

const reservationLeaseErrorView = () => html`<div id="rf-lease-error" class="sp-warn" role="alert"></div>`;

export async function openReservationForm(id, opts = {}) {
  /* opts.mine — батлер дополняет свою бронь: даты, объект, категория, метка, заказчик и главный
     гость заперты (сервер всё равно проверяет, stays.mine_res_edit) */
  const data = await loadReservationEditor(id, opts.isCurrent);
  if (!data) return;
  const { fund, r, lease } = data;
  const rFields = fund.fields.filter(f => f.target === 'reservation');
  const pins = new Map((r?.segments || []).filter(s => s.pinned).map(s => [s.index, s.unit_id]));
  const form = {
    occupants: (r?.occupants || []).map(o => ({ ...o })),
    moves: (r?.moves || []).map((mv, i) => ({ ...mv, pin: pins.get(i + 1) ?? null })),
    logistics: (r?.logistics || []).map(l => ({ ...l })),
    companions: (r?.companions || []).map(c => ({ ...c })),
    firstSegment: { pin: pins.get(0) ?? null },
  };
  const catCode = cid => fund.categories.find(c => c.id === Number(cid))?.code || '#' + cid;
  /* категории фонда на дату заезда (§5); текущее значение, которого в фонде нет, остаётся выбранным —
     иначе браузер молча подставит первую категорию, и сохранение запишет ложный «апгрейд» */
  const catOptions = (cats, cur) => {
    const list = cur != null && cur !== '' && !cats.some(c => c.id === Number(cur))
      ? [...cats, { id: Number(cur), code: fund.categories.find(c => c.id === Number(cur))?.code || '#' + cur, title: 'нет в фонде на эту дату' }]
      : cats;
    return html`${list.map(c => optionView(c.id, `${c.code} · ${c.title}`, cur))}`;
  };
  /* VIP-коды: действующие; архивный — только уже стоящий в брони, с пометкой (§3) */
  const codeList = (extraArchived, cur) => html`${optionView('', '—', cur)}${fund.vip_codes
    .filter(c => !c.archived || c.id === r?.vip_code_id || String(c.id) === String(extraArchived ?? ''))
    .map(c => optionView(c.id, `${c.code}${c.title ? ' — ' + c.title : ''}${c.archived ? ' (в архиве)' : ''}`, cur))}`;
  const escortHint = e => (e ? `по правилам: ${e.rule_reasons?.length ? 'нужен — ' + e.rule_reasons.join(', ') : 'не нужен'}` : '');
  openModal({
    title: r ? `Бронь ${r.number || '#' + r.id}` : 'Новая бронь', wide: true,
    onClose: lease?.release,
    body: html`
      ${lease ? reservationLeaseErrorView() : nothing}
      ${opts.mine ? html`<p class="muted">Условия брони, переезды, объекты и главные гости доступны для просмотра.
        Здесь можно изменить состав проживающих, логистику, сопровождающих и примечание.</p>` : nothing}
      <div class="grid-2">
        ${fieldRow('Номер брони (Fidelio)', textInput('rf-number', r?.number))}
        ${fieldRow('Категория', html`<select id="rf-category"></select>`)}
        ${fieldRow('Заезд', textInput('rf-check-in', r?.check_in, 'date'))}
        ${fieldRow('Выезд', textInput('rf-check-out', r?.check_out, 'date'))}
      </div>
      ${checkField('rf-early', 'Ранний заезд', r?.early)} ${checkField('rf-late', 'Поздний выезд', r?.late)}
      <div class="grid-2">
        ${fieldRow('VIP-код', html`<select id="rf-vip-code"></select>`)}
        ${fieldRow('Сопровождение', html`<select id="rf-escort">${Object.entries(STAYS_ESCORT_MODE).map(([k, t]) => optionView(k, t, r?.escort_mode || 'rules'))}</select>`)}
      </div>
      <div class="muted" id="rf-escort-hint">${escortHint(r?.escort)}</div>
      <div class="grid-2">
        ${fieldRow('Метка', html`<select id="rf-label"></select>`)}
        ${fieldRow('Заказчик', textInput('rf-customer', r?.customer))}
        ${fieldRow('Оплата за', html`<select id="rf-paid"></select>`)}
      </div>
      ${fieldRow('Примечание', html`<textarea id="rf-note" rows="2" .value=${r?.note || ''}></textarea>`)}
      <h4>Гости</h4><div id="rf-occupants"></div>
      <div class="sb-toolbar"><input type="search" id="rf-guest-q" placeholder="Найти гостя: фамилия или телефон"></div>
      <div id="rf-guest-res"></div>
      <div class="sb-toolbar"><input id="rf-new-last" placeholder="Новый гость: фамилия">
        <label class="chk"><input type="checkbox" id="rf-new-special"> ${STAYS_SPECIAL_MARK}Особый гость</label>
        <button class="btn btn-sm" id="rf-new-add">+ Новый гость</button></div>
      <h4>Переезды</h4><div id="rf-moves"></div>
      ${opts.mine ? nothing : html`<button class="btn btn-sm btn-ghost" id="rf-move-add">+ Переезд</button>`}
      <h4>Объекты</h4><div id="rf-pins"></div>
      <div id="rf-linked-box"></div>
      <h4>Логистика</h4><div id="rf-logistics"></div><button class="btn btn-sm btn-ghost" id="rf-log-add">+ Рейс / трансфер / авто</button>
      <h4>Сопровождающие</h4><div id="rf-companions"></div><button class="btn btn-sm btn-ghost" id="rf-comp-add">+ Охрана / водитель / няня…</button>
      ${rFields.length ? html`<h4>Дополнительно</h4><div class="grid-2">${fieldInputs(rFields, r?.fields, 'data-rf-field')}</div>` : nothing}
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: formFootView(),
    onMount(m) {
      const val = sel => $(sel, m).value;
      const readFields = bindFieldValues(m, 'data-rf-field', r?.fields);
      /* списки с содержимым, которое форма перерисовывает сама, — пустые в шаблоне, наполняются здесь */
      const fillCats = (cats, cat, paid) => {
        render(catOptions(cats, cat), $('#rf-category', m));
        render(catOptions(cats, paid), $('#rf-paid', m));
      };
      fillCats(fund.categories, r?.category_id, r?.paid_category_id ?? r?.category_id);
      const fillCodes = (extraArchived, cur) => render(codeList(extraArchived, cur), $('#rf-vip-code', m));
      fillCodes(null, r?.vip_code_id);
      render(html`${optionView('', '—', r?.label_id)}${fund.labels.map(l => optionView(l.id, l.title, r?.label_id))}`, $('#rf-label', m));
      if (opts.mine) {
        ['#rf-number', '#rf-category', '#rf-check-in', '#rf-check-out', '#rf-early', '#rf-late', '#rf-vip-code', '#rf-escort',
          '#rf-label', '#rf-customer', '#rf-paid', '#rf-new-add', '#rf-new-last']
          .forEach(sel => { $(sel, m).disabled = true; });
      }
      /* главный гость выбран — VIP-код брони из его профиля (§3.1); можно поменять вручную */
      const takeCode = o => {
        if (opts.mine || o.vip_code_id === undefined) return;
        const sel = $('#rf-vip-code', m), v = String(o.vip_code_id ?? '');
        /* архивный код профиля в списке не предлагается, но копия из профиля его принимает (§3.1) */
        fillCodes(v, sel.value || null);
        if ([...sel.options].some(x => x.value === v)) sel.value = v;
      };
      const drawOcc = () => {
        render(form.occupants.length ? form.occupants.map((o, i) => html`<div class="sb-line">
          <b>${o.name || ''}</b>
          ${opts.mine ? html`<span class="muted">${STAYS_ROLE[o.role]}</span>`
            : html`<select data-occ-role=${i} @change=${e => { o.role = e.target.value; if (o.role === 'main') takeCode(o); }}>${optionView('main', STAYS_ROLE.main, o.role)}${optionView('guest', STAYS_ROLE.guest, o.role)}</select>`}
          ${opts.mine && o.role === 'main' ? html`<span>${dateRu(o.date_from)} – ${dateRu(o.date_to)}</span>` : html`
            <input type="date" data-occ-from=${i} .value=${o.date_from || ''} @change=${e => { o.date_from = e.target.value; }}> –
            <input type="date" data-occ-to=${i} .value=${o.date_to || ''} @change=${e => { o.date_to = e.target.value; }}>
            <button class="btn btn-sm btn-ghost" data-occ-del=${i} @click=${() => { form.occupants.splice(i, 1); drawOcc(); }}>×</button>`}
          </div>`)
          : html`<div class="muted">Гостей пока нет</div>`, $('#rf-occupants', m));
      };
      const addGuest = (gid, name, vipCode) => {
        const o = { guest_id: gid, name, vip_code_id: vipCode, role: opts.mine || form.occupants.some(x => x.role === 'main') ? 'guest' : 'main',
          date_from: val('#rf-check-in'), date_to: val('#rf-check-out') };
        form.occupants.push(o);
        if (o.role === 'main') takeCode(o);
        drawOcc();
      };
      // Сервер нумерует сегменты по дате. Закрепление хранится в строке переезда.
      const datedMoves = () => form.moves.filter(mv => mv.move_date)
        .sort((a, b) => a.move_date.localeCompare(b.move_date));
      const drawMoves = () => {
        if (opts.mine) {
          render(form.moves.length ? form.moves.map(mv => html`<div class="sb-line">
            ${dateRu(mv.move_date)} · ${catCode(mv.category_id)}</div>`) : html`<span class="muted">Переездов нет</span>`, $('#rf-moves', m));
          return;
        }
        render(html`${form.moves.map((mv, i) => html`<div class="sb-line">
          <input type="date" data-mv-date=${i} .value=${mv.move_date || ''} @change=${e => { mv.move_date = e.target.value; drawPins(); }}>
          <select data-mv-cat=${i} @change=${e => { mv.category_id = Number(e.target.value); drawPins(); }}>${fund.categories.map(c => optionView(c.id, c.code, mv.category_id))}</select>
          <button class="btn btn-sm btn-ghost" data-mv-del=${i} @click=${() => { form.moves.splice(i, 1); drawMoves(); drawPins(); }}>×</button></div>`)}`, $('#rf-moves', m));
      };
      const drawPins = () => {
        if (opts.mine) {
          render(r.segments.map(s => {
            const unit = fund.units.find(u => u.id === s.unit_id);
            const label = unit?.label || (s.unit_id == null ? 'Без объекта' : 'Объект #' + s.unit_id);
            return html`<div class="sb-line">Сегмент ${s.index + 1} (${catCode(s.category_id)}) ·
              ${dateRu(s.start)} – ${dateRu(s.end)}: <b>${label}</b>${s.pinned ? html`<span class="muted"> · закреплён</span>` : nothing}
            </div>`;
          }), $('#rf-pins', m));
          return;
        }
        const segments = [form.firstSegment, ...datedMoves()];
        render(html`${segments.map((segment, i) => {
          const cid = i === 0 ? Number(val('#rf-category')) : segment.category_id;
          return html`<div class="sb-line">Сегмент ${i + 1} (${catCode(cid)})${segment.move_date ? html` · ${dateRu(segment.move_date)}` : nothing}:
            <select id=${'rf-unit-' + i} data-pin=${i} @change=${e => { segment.pin = e.target.value ? Number(e.target.value) : null; }}>${optionView('', 'Авто')}${fund.units.filter(u => u.category_id === cid && u.active)
              .map(u => optionView(u.id, u.label, segment.pin))}</select></div>`;
        })}`, $('#rf-pins', m));
        $$('[data-pin]', m).forEach((select, i) => {
          const value = String(segments[i].pin ?? '');
          select.value = [...select.options].some(option => option.value === value) ? value : '';
        });
      };
      const drawLog = () => {
        render(html`${form.logistics.map((l, i) => html`<div class="sb-line">
          <select data-lg-kind=${i} @change=${e => { l.kind = e.target.value; }}>${optionView('flight', 'рейс', l.kind)}${optionView('transfer', 'трансфер', l.kind)}${optionView('car', 'автомобиль', l.kind)}</select>
          <input type="date" data-lg-date=${i} .value=${l.date || ''} @change=${e => { l.date = e.target.value; }}><input type="time" data-lg-time=${i} .value=${l.time || ''} @change=${e => { l.time = e.target.value; }}>
          <input data-lg-desc=${i} .value=${l.description || ''} placeholder="SU1234, Mercedes А123ВС…" @change=${e => { l.description = e.target.value; }}>
          <button class="btn btn-sm btn-ghost" data-lg-del=${i} @click=${() => { form.logistics.splice(i, 1); drawLog(); }}>×</button></div>`)}`, $('#rf-logistics', m));
      };
      const drawComp = () => {
        render(html`${form.companions.map((c, i) => html`<div class="sb-line">
          <select data-cp-kind=${i} @change=${e => { c.kind = e.target.value; }}>${Object.entries(STAYS_COMPANION).map(([k, t]) => optionView(k, t, c.kind))}</select>
          <input data-cp-desc=${i} .value=${c.description || ''} placeholder="Описание" @change=${e => { c.description = e.target.value; }}>
          <button class="btn btn-sm btn-ghost" data-cp-del=${i} @click=${() => { form.companions.splice(i, 1); drawComp(); }}>×</button></div>`)}`, $('#rf-companions', m));
      };
      drawOcc(); drawMoves(); drawPins(); drawLog(); drawComp();
      $('#rf-comp-add', m).onclick = () => { form.companions.push({ kind: 'other', description: '' }); drawComp(); };

      /* даты брони меняются — гости «на весь срок» едут вместе с ними */
      let prev = { ci: val('#rf-check-in'), co: val('#rf-check-out') };
      const follow = () => {
        const ci = val('#rf-check-in'), co = val('#rf-check-out');
        form.occupants.forEach(o => {
          if (!o.date_from || o.date_from === prev.ci) o.date_from = ci;
          if (!o.date_to || o.date_to === prev.co) o.date_to = co;
        });
        prev = { ci, co }; drawOcc();
      };
      /* «Категория» и «Оплата за» — из фонда на дату заезда; пока даты нет — из фонда на сегодня */
      const snapCats = {};
      const reloadCats = async () => {
        const d = val('#rf-check-in');
        if (!/^\d{4}-\d\d-\d\d$/.test(d)) return;
        if (!snapCats[d]) {
          try { snapCats[d] = (await api('/api/stays/fund/snapshot?date=' + d, { silent: true })).categories; } catch (e) { return; }
        }
        if (!$('#rf-check-in', m)) return;                // форму закрыли, пока шёл запрос
        if (val('#rf-check-in') !== d) return;            // дату успели сменить — этот ответ устарел
        fillCats(snapCats[d], $('#rf-category', m).value, $('#rf-paid', m).value);
      };
      if (!opts.mine) {
        $('#rf-check-in', m).onchange = () => { follow(); reloadCats(); };
        if (r?.check_in) reloadCats();
      }
      $('#rf-check-out', m).onchange = follow;
      /* «оплата за» следует за категорией, пока её не выбрали отдельно */
      let paidTouched = !!r && (r.paid_category_id ?? r.category_id) !== r.category_id;
      $('#rf-paid', m).onchange = () => { paidTouched = true; };
      $('#rf-category', m).onchange = () => { if (!paidTouched) $('#rf-paid', m).value = val('#rf-category'); drawPins(); };
      const addMove = $('#rf-move-add', m);
      if (addMove) addMove.onclick = () => { form.moves.push({ move_date: '', category_id: Number(val('#rf-category')), pin: null }); drawMoves(); };
      $('#rf-log-add', m).onclick = () => { form.logistics.push({ kind: 'transfer', date: val('#rf-check-in'), time: '', description: '' }); drawLog(); };
      let timer = null;
      $('#rf-guest-q', m).oninput = e => {
        clearTimeout(timer);
        const results = $('#rf-guest-res', m);
        const fresh = loadGenerationFor(results);
        const q = e.target.value.trim();
        render(nothing, results);
        if (q.length < 2) return;
        timer = setTimeout(async () => {
          if (!results.isConnected) return;
          let found;
          try {
            found = await api('/api/stays/guests?details=1&q=' + encodeURIComponent(q), { silent: true });
          } catch (err) {
            if (fresh() && results.isConnected) render(html`<span role="alert">${err.message}</span>`, results);
            return;
          }
          if (!fresh() || !results.isConnected) return;
          render(found.length ? html`${found.map(g => html`<button class="btn btn-sm btn-ghost guest-pick-button" data-pick-guest=${g.id} data-name=${g.short} data-code=${g.vip_code_id ?? ''}
            @click=${() => { addGuest(g.id, g.short, g.vip_code_id ?? null); render(nothing, $('#rf-guest-res', m)); }}>
            ${guestPickContent(g, g.special ? STAYS_SPECIAL_MARK : '')}</button>`)}`
            : html`<span class="muted">не найдено</span>`, results);
        }, 300);
      };
      $('#rf-new-add', m).onclick = async () => {
        const last = val('#rf-new-last').trim();
        if (!last) { toast('Укажите фамилию гостя', 'err'); return; }
        try {
          const g = await api('/api/stays/guests', { method: 'POST', body: { last_name: last, special: $('#rf-new-special', m).checked } });
          addGuest(g.id, g.last_name, null); $('#rf-new-last', m).value = '';
        } catch (e) { toast(e.message, 'err'); }
      };
      const body = () => {
        const moves = datedMoves();
        const terms = opts.mine ? Object.fromEntries([
          'number', 'category_id', 'check_in', 'check_out', 'early', 'late', 'escort_mode', 'vip_code_id', 'label_id',
          'customer', 'paid_category_id',
        ].map(key => [key, r[key]])) : {
          number: val('#rf-number'), category_id: Number(val('#rf-category')),
          check_in: val('#rf-check-in'), check_out: val('#rf-check-out'),
          early: $('#rf-early', m).checked, late: $('#rf-late', m).checked, escort_mode: val('#rf-escort'),
          vip_code_id: val('#rf-vip-code') ? Number(val('#rf-vip-code')) : null,
          label_id: val('#rf-label') ? Number(val('#rf-label')) : null,
          customer: val('#rf-customer'), paid_category_id: Number(val('#rf-paid')),
        };
        return {
          ...terms, note: val('#rf-note'),
          group_id: r?.group_id ?? null, fields: readFields(),
          occupants: form.occupants.map(({ id: oid, guest_id, role, date_from, date_to }) => ({ id: oid, guest_id, role, date_from, date_to })),
          moves: moves.map(({ move_date, category_id }) => ({ move_date, category_id })),
          logistics: form.logistics, companions: form.companions,
          pins: opts.mine ? null : Object.fromEntries([form.firstSegment, ...moves].map(({ pin }, i) => [i, pin])),
          version: r?.version,
          edit_token: lease?.token,
        };
      };
      /* предпросмотр: подсказка правил на даты формы и смена кода («код 13 → 03» при смене главного) */
      const codeChange = res => {
        const now = res.result?.vip_code?.code || '—', was = r?.vip_code?.code || '—';
        return now !== was ? html`<div data-code-change>VIP-код: ${was} → <b>${now}</b></div>` : nothing;
      };
      const flow = previewThenSave({ url: r ? `/api/stays/reservations/${r.id}` : '/api/stays/reservations',
        method: r ? 'PUT' : 'POST', body, out: () => $('#rf-preview-out', m), extra: codeChange });
      const preview = flow.preview;
      const escortOut = $('#rf-escort-hint', m);
      flow.preview = async () => {
        const res = await preview();
        if (escortOut.isConnected) escortOut.textContent = escortHint(res.result?.escort);
        return res;
      };
      staysBindFoot(m, flow, opts.onSaved, 'Бронь сохранена', { lease });
      /* связанных гостей батлера догружаем после привязки кнопок — иначе ранний клик «Сохранить» терялся */
      if (opts.mine) (async () => {
        /* батлер: вместо поиска по всем гостям — прямые связи проживающих брони и их родня по семейному
           дереву, в том числе вычисленная (бабушка жены, внук) — то же правило, что проверяет сервер */
        ['#rf-guest-q', '#rf-new-last', '#rf-new-special', '#rf-new-add'].forEach(sel => { $(sel, m).closest('.sb-toolbar').style.display = 'none'; });
        const have = new Set(form.occupants.map(o => o.guest_id));
        const [cards, fams] = await Promise.all([
          Promise.all([...have].map(gid => api(`/api/stays/guests/${gid}`, { silent: true }).catch(() => null))),
          Promise.all([...have].map(gid => api(`/api/stays/guests/${gid}/family`, { silent: true }).catch(() => null)))]);
        const linked = new Map();
        cards.filter(Boolean).forEach(c => c.links.forEach(l => { if (!have.has(l.guest_id)) linked.set(l.guest_id, l); }));
        fams.filter(Boolean).forEach(f => {
          const names = new Map(f.people.map(p => [p.id, p.name]));
          f.kin.forEach(k => {
            if (!have.has(k.person_id) && !linked.has(k.person_id)) {
              linked.set(k.person_id, { guest_id: k.person_id, name: names.get(k.person_id) || '#' + k.person_id, label: k.title });
            }
          });
        });
        render(linked.size ? html`<div class="sb-line"><select id="rf-linked">${[...linked.values()].map(l =>
          html`<option value=${l.guest_id}>${l.name} · ${l.label}</option>`)}</select>
          <button class="btn btn-sm" id="rf-linked-add" @click=${() => { const l = linked.get(Number(val('#rf-linked'))); addGuest(l.guest_id, l.name); }}>+ Добавить связанного гостя</button></div>` : nothing,
        $('#rf-linked-box', m));
      })().catch(() => toast('Не удалось прочитать связи гостей. Откройте бронь заново.', 'err'));
    },
  });
}

/* ─────────────── «Перенести» сегмент брони в другой объект или категорию ─────────────── */
export async function openTransferForm(rid, segIndex, onSaved, isCurrent) {
  const data = await loadReservationEditor(rid, isCurrent);
  if (!data) return;
  const { fund, r, lease } = data;
  const seg = r.segments[segIndex];
  if (!seg) {
    void lease.release();
    throw new Error('Сегмент брони изменился. Откройте карточку заново.');
  }
  const units = cid => fund.units.filter(u => u.category_id === Number(cid) && u.active);
  const unitOptions = cid => html`<option value="">Авто</option>${units(cid).map(u =>
    html`<option value=${u.id} ?selected=${u.id === seg.unit_id && seg.pinned}>${u.label}</option>`)}`;
  openModal({
    title: `Перенести бронь ${r.number || '#' + r.id}`, subtitle: `${dateRu(seg.start)}–${dateRu(seg.end)}`,
    onClose: lease.release,
    body: html`${reservationLeaseErrorView()}${fieldRow('Категория', html`<select id="tf-cat">${fund.categories.map(c =>
        html`<option value=${c.id} ?selected=${c.id === seg.category_id}>${c.code} · ${c.title}</option>`)}</select>`)}
      ${fieldRow('Объект', html`<select id="tf-unit"></select>`)}
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: formFootView(),
    onMount(m) {
      render(unitOptions(seg.category_id), $('#tf-unit', m));
      $('#tf-cat', m).onchange = e => { render(unitOptions(e.target.value), $('#tf-unit', m)); };
      const body = () => {
        const cat = Number($('#tf-cat', m).value);
        const moves = r.moves.map((mv, i) => (i === segIndex - 1 ? { ...mv, category_id: cat } : mv));
        return { ...r, edit_token: lease.token, category_id: segIndex === 0 ? cat : r.category_id, moves,
          occupants: r.occupants.map(({ id: oid, guest_id, role, date_from, date_to }) => ({ id: oid, guest_id, role, date_from, date_to })),
          pins: { [segIndex]: $('#tf-unit', m).value ? Number($('#tf-unit', m).value) : null } };
      };
      const flow = previewThenSave({ url: `/api/stays/reservations/${rid}`, method: 'PUT', body,
        out: () => $('#rf-preview-out', m) });
      staysBindFoot(m, flow, onSaved, 'Бронь перенесена', { lease });
    },
  });
}

/* ─────────────── Назначение батлеров: шаблон с предпросмотром дельты покрытия ─────────────── */
export async function openCoverageForm(card, onSaved) {
  const fund = await staysFund(true);
  const escorts = fund.escorts.filter(e => e.active);
  const lastNight = staysAddDays(card.check_out, -1);
  const guests = [...new Map(card.occupants.map(o => [o.guest_id, o])).values()];
  const people = escorts.map(e => html`<option value=${e.employee_id}>${e.name}</option>`);
  openModal({
    title: `Батлеры брони ${card.number || '#' + card.id}`, wide: true,
    subtitle: 'Шаблон заполняет только пустые дни; ручные назначения остаются, пока не выбрано «заменить»',
    body: html`<div class="grid-2">
        ${fieldRow('Как назначить', html`<select id="cf-kind"><option value="pair">пара посменно (по Графику)</option>
          <option value="single">один на весь срок</option><option value="manual">вручную по дням</option></select>`)}
        <div class="cf-tpl">${fieldRow('Батлер A / X', html`<select id="cf-b1">${people}</select>`)}</div>
        <div id="cf-b2-wrap">${fieldRow('Батлер B', html`<select id="cf-b2">${people}</select>`)}</div>
        <div class="cf-tpl">${fieldRow('С', textInput('cf-first', card.check_in, 'date'))}</div>
        <div class="cf-tpl">${fieldRow('По (последняя ночь)', textInput('cf-last', lastNight, 'date'))}</div>
      </div>
      <div id="cf-days" style="display:none">${card.coverage.map(d => {
        const cur = d.butlers.length === 1 ? d.butlers[0].employee_id : '';
        return html`<div class="sb-line"><span style="width:90px">${dateRu(d.day)}</span>
          <select data-cf-day=${d.day} data-was=${cur}><option value="">— нет</option>${escorts.map(e =>
            html`<option value=${e.employee_id} ?selected=${e.employee_id === cur}>${e.name}</option>`)}</select>
          ${d.butlers.length > 1 ? html`<span class="muted">сейчас: ${d.butlers.map(x => x.name).join(', ')}</span>` : nothing}</div>`;
      })}</div>
      ${card.group_id ? checkField('cf-group', 'На всю группу совместного проживания', false) : nothing}
      <div class="sb-line"><span class="muted">Только эти гости (пусто — все):</span>${guests.map(g =>
        html`<label class="chk"><input type="checkbox" data-cf-guest=${g.guest_id}> ${g.guest}</label>`)}</div>
      ${checkField('cf-replace', 'Заменить уже назначенных', false)}
      <div class="sb-line"><button class="btn btn-sm btn-ghost" id="cf-cand">Подобрать на ${dateRu(card.check_in)}</button><span id="cf-cand-out"></span></div>
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: formFootView(),
    onMount(m) {
      const kind = $('#cf-kind', m);
      const sync = () => {
        const manual = kind.value === 'manual';
        $('#cf-b2-wrap', m).style.display = kind.value === 'pair' ? '' : 'none';
        $$('.cf-tpl', m).forEach(el => { el.style.display = manual ? 'none' : ''; });
        $('#cf-days', m).style.display = manual ? '' : 'none';
        $('#cf-replace', m).closest('label').style.display = manual ? 'none' : '';
      };
      kind.onchange = sync; sync();
      const scope = () => {
        const ids = $$('[data-cf-guest]', m).filter(c => c.checked).map(c => Number(c.dataset.cfGuest));
        const group = $('#cf-group', m)?.checked;
        return { reservation_id: group ? null : card.id, group_id: group ? card.group_id : null, guest_ids: ids };
      };
      $('#cf-cand', m).onclick = async () => {
        try {
          const sc = scope();
          const q = new URLSearchParams({ day: card.check_in, guest_ids: sc.guest_ids.join(',') });
          if (sc.group_id) q.set('group_id', sc.group_id); else q.set('reservation_id', sc.reservation_id);
          const got = await api('/api/stays/coverage/candidates?' + q);
          render(got.length ? html`${got.map(c => html`<button class="btn btn-sm btn-ghost" data-pick-emp=${c.employee_id}
            @click=${() => { $('#cf-b1', m).value = c.employee_id; }}>
            ${c.name}${c.knows_guest ? ' · знает гостя' : ''} · ${staysWeight(c.load_after)}</button>`)}` : html`<span class="muted">свободных на смене нет</span>`,
          $('#cf-cand-out', m));
        } catch (e) { toast(e.message, 'err'); }
      };
      const out = () => $('#rf-preview-out', m);
      const template = previewThenSave({ url: '/api/stays/coverage/template', method: 'POST', out,
        body: () => ({ ...scope(), kind: kind.value, first: $('#cf-first', m).value, last: $('#cf-last', m).value,
          replace: $('#cf-replace', m).checked,
          butlers: kind.value === 'pair' ? [Number($('#cf-b1', m).value), Number($('#cf-b2', m).value)] : [Number($('#cf-b1', m).value)] }) });
      /* вручную: только изменённые дни, одной операцией с одним предпросмотром */
      const manual = previewThenSave({ url: '/api/stays/coverage/days', method: 'PUT', out,
        body: () => ({ ...scope(), days: $$('[data-cf-day]', m).filter(s => s.value !== s.dataset.was)
          .map(s => ({ day: s.dataset.cfDay, employee_id: s.value ? Number(s.value) : null })) }) });
      const flow = {
        preview: () => (kind.value === 'manual' ? manual : template).preview(),
        save: () => (kind.value === 'manual' ? manual : template).save(),
      };
      staysBindFoot(m, flow, onSaved, 'Батлеры назначены');
    },
  });
}

/* ─────────────── Совместное проживание (§3.3): одна операция с предпросмотром ─────────────── */
export async function openGroupForm(card, onSaved) {
  const cands = await api(`/api/stays/reservations/${card.id}/cohabit`);
  const mates = cands.filter(c => card.group_id && c.group_id === card.group_id);
  const free = cands.filter(c => !card.group_id || c.group_id !== card.group_id);
  const row = c => `${c.number || '#' + c.reservation_id} · ${c.main_guest || 'без гостя'} · ${dateRu(c.check_in)}–${dateRu(c.check_out)}`;
  openModal({
    title: `Совместное проживание · ${card.number || '#' + card.id}`,
    subtitle: 'Брони одной категории в одном объекте, каждая на своего гостя; переезды у группы общие',
    body: html`${mates.length ? html`<h4>Уже вместе</h4>${mates.map(c => html`<div>${row(c)}</div>`)}
        ${checkField('gr-leave', 'Вывести эту бронь из группы', false)}` : nothing}
      <h4>Проживать вместе с</h4>${free.length ? free.map(c => html`<label class="chk"><input type="checkbox" data-cohabit=${c.reservation_id}> ${row(c)}
        ${c.group_id ? html`<span class="muted">(в своей группе)</span>` : nothing}</label>`) : html`<p class="muted">Подходящих броней нет</p>`}
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: formFootView(),
    onMount(m) {
      const out = () => $('#rf-preview-out', m);
      const leave = () => $('#gr-leave', m)?.checked;
      const join = previewThenSave({ url: '/api/stays/groups/join', method: 'POST', out,
        body: () => ({ reservation_ids: [card.id, ...$$('[data-cohabit]', m).filter(c => c.checked).map(c => Number(c.dataset.cohabit))] }) });
      const quit = previewThenSave({ url: '/api/stays/groups/leave', method: 'POST', out, body: () => ({ reservation_id: card.id }) });
      staysBindFoot(m, { preview: () => (leave() ? quit : join).preview(), save: () => (leave() ? quit : join).save() },
        onSaved, 'Готово');
    },
  });
}

/* ─────────────── Карточка гостя (§6.5): профиль, семейное дерево, прочие связи, история ─────────────── */
export async function openGuestCard(gid, onChanged, options = {}) {
  const { onOpenFamily, onFamilyChanged, fromFamily = false, isCurrent, canOpen, returnFocusTo, whileMounted, silent = false } = options;
  const [g, fund, prefs0] = await Promise.all([api(`/api/stays/guests/${gid}/card`, { silent }), staysFund(),
    api(`/api/stays/guests/${gid}/prefs`, { silent })]);
  if ((isCurrent && !isCurrent()) || (whileMounted && !whileMounted.isConnected) || (!whileMounted && canOpen && !canOpen())) return;
  const titles = Object.fromEntries(fund.fields.filter(f => f.target === 'guest').map(f => [f.code, f.title]));
  /* правка: stays.edit — любой гость; батлер (stays.mine_guest_edit) — свой: карточку он открывает только
     у своих, анкетные поля в форме заперты (сервер проверяет и принадлежность, и поля) */
  const full = can('stays.edit');
  const edit = !!g.editable;
  const other = g.links.filter(l => !STAYS_FAMILY_LINK.has(l.kind));
  const marriages = g.links.filter(l => l.kind === 'spouse');
  const prefsShown = Object.entries(g.preferences).filter(([, v]) => v);
  const name = [g.last_name, g.first_name, g.middle_name].filter(Boolean).join(' ');
  const familyCanvas = !!onOpenFamily || fromFamily;
  const showFamilyEditor = () => openModal({
    title: 'Семейные связи', subtitle: name, wide: true, background: $('#drawer'),
    body: html`<div class="ft" data-family-editor><p class="muted" role="status">Загрузка семейных связей…</p></div>`,
    footer: html`<button type="button" class="btn btn-ghost" data-close @click=${closeModal}>Закрыть редактор</button>`,
    onMount(m) {
      const editor = $('[data-family-editor]', m);
      renderFamilyTree(editor, gid, { editable: edit, onChange: onFamilyChanged })
        .catch(() => render(html`<p role="alert">Не удалось прочитать семейное дерево. Откройте редактор заново.</p>`, editor));
    },
  });
  return openDrawer({
    title: `${g.special ? STAYS_SPECIAL_MARK : ''}${name}`,
    background: familyCanvas ? $('#app') : null, returnFocusTo,
    subtitle: [g.vip_code ? `VIP-код ${g.vip_code.code}${g.vip_code.archived ? ' (в архиве)' : ''}` : '', g.phone_display, g.email, g.birth_date ? 'др ' + dateRu(g.birth_date) : ''].filter(Boolean).join(' · '),
    body: html`${familyCanvas && (onOpenFamily || edit) ? html`<div class="sb-line">
        ${onOpenFamily ? html`<button type="button" class="btn btn-sm" data-gc-family-open
          @click=${() => onOpenFamily({ id: gid, name })}>Открыть семейное дерево</button>` : nothing}
        ${edit ? html`<button type="button" class="btn btn-sm btn-ghost" data-gc-family-edit
          @click=${showFamilyEditor}>Редактировать связи</button>` : nothing}
      </div>` : nothing}
      ${marriages.length ? html`<section aria-label="Браки"><h4>Браки</h4>
        ${marriages.map(marriage => {
          const start = marriage.marriage_start;
          const day = start ? Number(start.slice(8, 10)) : null;
          const month = start ? MONTHS_GEN[Number(start.slice(5, 7)) - 1] : null;
          return html`<div class="sb-line">
            <b>${marriage.name}</b><span class="muted">${marriage.former ? 'Брак завершён' : 'Действующий брак'}</span>
            ${start ? html`<span>Начало · ${dateRu(start)}</span>` : nothing}
            ${marriage.marriage_end ? html`<span>Окончание · ${dateRu(marriage.marriage_end)}</span>` : nothing}
            ${!marriage.former && day && month ? html`<strong>Годовщина свадьбы · ${day} ${month}</strong>` : nothing}
          </div>`;
        })}
      </section>` : nothing}<div class="grid-2">
        <div><h4>Предпочтения</h4>${prefsShown.length ? prefsShown.map(([k, v]) => html`<div>${guestPreferenceLabel(k)}: ${v}</div>`) : html`<span class="muted">нет</span>`}
          <h4>Предпочитает</h4><div id="gc-prefs"></div>
          ${g.special_dates.length ? html`<h4>Особые даты</h4>${g.special_dates.map(d => html`<div>${dateRu(d.date)} — ${d.what}</div>`)}` : nothing}
          ${Object.keys(g.fields).length ? html`<h4>Дополнительно</h4>${Object.entries(g.fields).map(([k, v]) => html`<div>${titles[k] || k}: ${String(v)}</div>`)}` : nothing}
          ${g.note ? html`<h4>Примечание</h4><p>${g.note}</p>` : nothing}</div>
        <div><h4>Прочие связи</h4><div id="gc-links">${other.length ? other.map(l => html`<div class="sb-line">${l.name} <span class="muted">${l.label}</span>
            ${edit ? html`<button class="btn btn-sm btn-ghost" data-link-del=${l.id}>×</button>` : nothing}</div>`) : html`<span class="muted">нет</span>`}</div>
          ${edit ? html`<div class="sb-line"><input type="search" id="gc-link-q" placeholder="Связать с гостем: фамилия">
            <select id="gc-link-kind">${Object.entries(STAYS_LINK).filter(([k]) => !STAYS_FAMILY_LINK.has(k)).map(([k, t]) => html`<option value=${k}>${t}</option>`)}</select>
            <button class="btn btn-sm" id="gc-link-add" disabled>Связать</button></div><div id="gc-link-res"></div>` : nothing}</div>
      </div>
      ${familyCanvas ? nothing : html`<h4>Семейное дерево</h4><div id="gc-family" class="ft"></div>`}
      <h4>История проживаний</h4>
      <div id="gc-history" class="sb-history">${g.stays.length ? g.stays.map(x => html`<div><b>${x.number || '#' + x.reservation_id}</b> · ${x.units.join(' → ') || 'без объекта'}
        · ${dateRu(x.date_from)}–${dateRu(x.date_to)} · ${STAYS_ROLE[x.role]} · ${x.status_title}
        ${x.butlers.length ? html`<div class="muted">вели: ${x.butlers.join(', ')}</div>` : nothing}</div>`) : html`<span class="muted">проживаний нет</span>`}</div>`,
    footer: html`<button class="btn btn-ghost" data-close>${fromFamily ? 'К дереву' : 'Закрыть'}</button>
      ${taskContextAction({ kind: 'guest', guest_id: gid, label: name })}
      ${edit ? html`<button class="btn btn-primary" id="gc-edit">Изменить профиль</button>` : nothing}`,
    onMount(m) {
      $('[data-close]', m).onclick = closeDrawer;
      const content = m.firstElementChild;
      const reopen = () => openGuestCard(gid, onChanged, { ...options, whileMounted: content })
        .catch(err => { if (content.isConnected) toast(err.message, 'err'); });
      const oldTree = $('#gc-family', m);
      if (oldTree) {
        render(html`<div class="skel-wrap"><div class="skel-line skel-lg"></div><div class="skel-line"></div><div class="skel-line"></div></div>`, oldTree);
        renderFamilyTree(oldTree, gid, { editable: edit }).catch(e => toast(e.message, 'err'));
      }
      renderGuestPrefs($('#gc-prefs', m), gid, prefs0, fund, edit, onChanged);
      const ed = $('#gc-edit', m);
      if (ed) {
        const available = () => content.isConnected && !m.inert && (!isCurrent || isCurrent());
        ed.onclick = () => openGuestForm(gid, () => { reopen(); if (onChanged) onChanged(); }, {
          mine: !full, isCurrent: available,
        }).catch(err => { if (available()) toast(err.message, 'err'); });
      }
      $$('[data-link-del]', m).forEach(b => {
        b.onclick = async () => {
          try { await api(`/api/stays/guest-links/${b.dataset.linkDel}`, { method: 'DELETE' }); reopen(); } catch (e) { toast(e.message, 'err'); }
        };
      });
      const q = $('#gc-link-q', m);
      if (!q) return;
      const add = $('#gc-link-add', m);
      const kind = $('#gc-link-kind', m);
      const results = $('#gc-link-res', m);
      let picked = null;
      let timer = null;
      q.oninput = () => {
        clearTimeout(timer);
        const fresh = loadGenerationFor(results);
        const current = () => q.isConnected && fresh();
        picked = null;
        add.disabled = true;
        render(nothing, results);
        const query = q.value.trim();
        if (query.length < 2) return;
        timer = setTimeout(async () => {
          if (!current()) return;
          try {
            /* батлер связывает только со своими гостями — поиск среди своих */
            const found = await api(`/api/stays/guests?details=1&q=${encodeURIComponent(query)}${full ? '' : '&mine=1'}`, { silent: true });
            if (!current()) return;
            render(html`${found.filter(x => x.id !== gid).map(x => html`<button class="btn btn-sm btn-ghost guest-pick-button" data-link-pick=${x.id}
              @click=${() => {
                picked = x.id;
                q.value = guestPickName(x);
                add.disabled = false;
                render(nothing, results);
              }}>${guestPickContent(x)}</button>`)}`, results);
          } catch (e) {
            if (current()) toast(e.message, 'err');
          }
        }, 300);
      };
      add.onclick = async () => {
        if (picked === null) return;
        add.disabled = q.disabled = kind.disabled = true;
        try {
          await api(`/api/stays/guests/${gid}/links`, { method: 'POST', body: { guest_id: picked, kind: kind.value } });
          picked = null;
          if (q.isConnected) { toast('Связь добавлена'); reopen(); }
        } catch (e) {
          if (q.isConnected) toast(e.message, 'err');
        } finally {
          add.disabled = picked === null;
          q.disabled = kind.disabled = false;
        }
      };
    },
  });
}

/* Пожелания гостя к объекту (часть 2 §5): порядок в списке — важность (первое главное); в запросе
   priority убывает с позицией. Каждая правка сохраняется сразу — список целиком, PUT /guests/{id}/prefs. */
const STAYS_PREF_KIND = { group: 'узел', flag: 'флаг', unit: 'объект' };
function renderGuestPrefs(host, gid, initial, fund, editable, onChanged) {
  let list = initial.map(p => ({ kind: p.kind, ref_id: p.ref_id, title: p.title }));
  let kind = 'group';
  const options = {
    group: fund.groups.map(x => [x.id, x.path.map(i => fund.groups.find(y => y.id === i)?.title || '').join(' / ')]),
    flag: fund.flags.filter(f => !f.archived).map(f => [f.id, f.title]),
    unit: fund.units.map(u => [u.id, u.label]),
  };
  /* правка пожеланий пересчитывает распределение: сначала предпросмотр (?preview=1) — если чьи-то брони
     переедут или сервер откажет в овербукинге, показываем разницу и ждём «Применить» */
  const body = next => ({ prefs: next.map((p, i) => ({ kind: p.kind, ref_id: p.ref_id, priority: next.length - i })) });
  const url = `/api/stays/guests/${gid}/prefs`;
  let pending = null;
  const apply = async next => {
    pending = null;
    try {
      const r = await api(url, { method: 'PUT', body: body(next) });
      list = r.result.map(p => ({ kind: p.kind, ref_id: p.ref_id, title: p.title }));
      if (onChanged) onChanged();
    } catch (e) { toast(e.message, 'err'); }
    draw();
  };
  const save = async next => {
    try {
      const r = await api(`${url}?preview=1`, { method: 'PUT', body: body(next) });
      if (!r.diff.moved.length && !r.diff.warnings_added.length && !r.overbook_refused) { await apply(next); return; }
      pending = { next, diff: r.diff, refused: r.overbook_refused };
    } catch (e) { toast(e.message, 'err'); }
    draw();
  };
  const draw = () => {
    render(html`${list.length ? list.map((p, i) => html`<div class="sb-line" data-pref-row=${i}><b>${i + 1}.</b> ${STAYS_PREF_KIND[p.kind]}: ${p.title}
        ${editable ? html`<button class="btn btn-sm btn-ghost" data-pref-up=${i} ?disabled=${!i} title="Важнее"
            @click=${() => { const n = [...list]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; save(n); }}>↑</button>
          <button class="btn btn-sm btn-ghost" data-pref-del=${i} title="Убрать" @click=${() => save(list.filter((_, j) => j !== i))}>×</button>` : nothing}</div>`)
        : html`<span class="muted">нет</span>`}
      ${editable ? html`<div class="sb-line"><select data-pref-kind @change=${e => { kind = e.target.value; draw(); }}>${Object.entries(STAYS_PREF_KIND).map(([k, t]) => html`<option value=${k} ?selected=${k === kind}>${t}</option>`)}</select>
        <select data-pref-ref>${options[kind].map(([id, t]) => html`<option value=${id}>${t}</option>`)}</select>
        <button class="btn btn-sm" data-pref-add ?disabled=${!options[kind].length} @click=${e => {
          const ref = Number($('[data-pref-ref]', host).value);
          if (!ref) return;
          if (list.some(p => p.kind === kind && p.ref_id === ref)) { toast('Такое пожелание уже есть', 'warn'); return; }
          save([...list, { kind, ref_id: ref }]);
        }}>Добавить</button>
        ${options[kind].length ? nothing : html`<span class="muted">в справочнике пока нет вариантов</span>`}</div>
        ${pending ? html`<div class="sp-out" id="gc-pref-out"></div><div class="sb-line">
          <button class="btn btn-sm btn-primary" data-pref-apply ?disabled=${!!pending.refused} @click=${() => apply(pending.next)}>Применить</button>
          <button class="btn btn-sm btn-ghost" data-pref-cancel @click=${() => { pending = null; draw(); }}>Отмена</button></div>` : nothing}` : nothing}`, host);
    if (pending) renderPreview(pending.diff, $('#gc-pref-out', host), pending.refused);
  };
  draw();
}

/* ─────────────── Статус брони ─────────────── */
export function openStatusForm(card, onSaved) {
  const today = staysToday();
  openModal({
    title: `Статус брони ${card.number || '#' + card.id}`, subtitle: `Сейчас: ${card.status_title}`,
    body: html`${fieldRow('Новый статус', html`<select id="rs-status">${Object.entries(STAYS_STATUS).filter(([k]) => k !== card.status)
      .map(([k, t]) => html`<option value=${k}>${t}</option>`)}</select>`)}
      <div id="rs-new-ci-wrap">${fieldRow('Новая дата заезда (если гость приехал позже)', textInput('rs-new-ci', card.status === 'no_show' ? today : '', 'date'))}</div>
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: formFootView(),
    onMount(m) {
      $('#rs-new-ci-wrap', m).style.display = card.status === 'no_show' ? '' : 'none';
      const flow = previewThenSave({ url: `/api/stays/reservations/${card.id}/status`, method: 'POST',
        body: () => ({ status: $('#rs-status', m).value, version: card.version, new_check_in: $('#rs-new-ci', m).value || null }),
        out: () => $('#rf-preview-out', m) });
      staysBindFoot(m, flow, onSaved, 'Статус изменён');
    },
  });
}

/* ─────────────── Гость ─────────────── */
export async function openGuestForm(id, onSaved, opts = {}) {
  const [g, fund] = await Promise.all([id ? api(`/api/stays/guests/${id}`) : null, staysFund()]);
  if (opts.isCurrent && !opts.isCurrent()) return;
  const gFields = fund.fields.filter(f => f.target === 'guest');
  const dates = (g?.special_dates || []).map(d => ({ ...d }));
  /* батлер (opts.mine): анкетные поля только для чтения — менять можно предпочтения и заметки.
     При СОЗДАНИИ (нет g) поля открыты: батлер заводит гостя сам (раздел «Гости»); VIP-код,
     «особый» и «обновить в бронях» ему недоступны и в форме не рисуются (сервер всё равно откажет) */
  const locked = !!opts.mine && !!g;
  const butlerCreate = !!opts.mine && !g;
  /* «◆ Особый гость» и VIP-код — право stays.edit; архивный код виден, пока он стоит у гостя */
  const codes = fund.vip_codes.filter(c => !c.archived || c.id === g?.vip_code_id);
  const codeOptions = [['', '—'], ...codes.map(c => [c.id, `${c.code}${c.title ? ' — ' + c.title : ''}${c.archived ? ' (в архиве)' : ''}`])];
  const text = (id2, v, type = 'text') => html`<input id=${id2} type=${type} .value=${String(v ?? '')} ?disabled=${locked}>`;
  /* существующему гостю (не батлеру) — «Проверить»: смена кода идёт в брони той же операцией (§3.1) */
  const canPreview = !!g && !opts.mine;
  openModal({
    title: g ? `Гость ${g.last_name}` : 'Новый гость',
    body: html`${fieldRow('Фамилия', text('gf-last', g?.last_name))}${fieldRow('Имя', text('gf-first', g?.first_name))}
      ${fieldRow('Отчество', text('gf-middle', g?.middle_name))}${fieldRow('Телефон', text('gf-phone', g?.phone_display))}
      ${fieldRow('Email', text('gf-email', g?.email))}${fieldRow('Дата рождения', text('gf-birth', g?.birth_date, 'date'))}
      ${fieldRow('Пол', html`<select id="gf-gender" ?disabled=${locked}>${Object.entries(STAYS_GENDER).map(([k, t]) => optionView(k, t, g?.gender || ''))}</select>`)}
      ${butlerCreate ? nothing : html`<label class="chk"><input id="gf-special" type="checkbox" .checked=${!!g?.special} ?disabled=${locked}> ${STAYS_SPECIAL_MARK}Особый гость</label>
      ${fieldRow('VIP-код', html`<select id="gf-code" ?disabled=${locked}>${codeOptions.map(([v, t]) => optionView(v, t, g?.vip_code_id ?? ''))}</select>`)}`}
      <div id="gf-upd-row" hidden>${checkField('gf-upd', `обновить в бронях: ${g?.main_current ?? 0}`, true)}
        <div class="muted">текущие и будущие брони, где гость главный</div></div>
      ${fieldRow(guestPreferenceLabel('allergy'), textInput('gf-allergy', g?.preferences?.allergy))}
      ${fieldRow(guestPreferenceLabel('food'), textInput('gf-food', g?.preferences?.food))}
      ${fieldRow(guestPreferenceLabel('habits'), textInput('gf-habits', g?.preferences?.habits))}
      ${fieldRow('Примечание', html`<textarea id="gf-note" rows="2" .value=${g?.note || ''}></textarea>`)}
      <h4>Особые даты</h4><div id="gf-dates"></div><button class="btn btn-sm btn-ghost" id="gf-sd-add" type="button">+ Дата</button>
      ${gFields.length ? html`<h4>Дополнительно</h4>${fieldInputs(gFields, g?.fields, 'data-gf-field')}` : nothing}
      <div id="gf-conflict" class="sp-out" role="alert" hidden></div>
      <div id="rf-preview-out" class="sp-out"></div>`,
    footer: canPreview ? formFootView()
      : html`<button class="btn btn-ghost" data-close>Отмена</button><button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      const v = sel => $(sel, m).value;
      const readFields = bindFieldValues(m, 'data-gf-field', g?.fields);
      const codeId = () => (v('#gf-code') ? Number(v('#gf-code')) : null);
      const body = () => ({ last_name: v('#gf-last'), first_name: v('#gf-first'), middle_name: v('#gf-middle'),
        phone: v('#gf-phone'), email: v('#gf-email'), birth_date: v('#gf-birth') || null, gender: v('#gf-gender'),
        special: butlerCreate ? false : $('#gf-special', m).checked,
        vip_code_id: butlerCreate ? null : codeId(),
        ...(g ? { revision: g.revision, update_reservations: $('#gf-upd', m).checked } : {}),
        preferences: { ...(g?.preferences || {}), allergy: v('#gf-allergy'), food: v('#gf-food'), habits: v('#gf-habits') },
        special_dates: dates.filter(d => d.date && d.what),
        fields: readFields(), note: v('#gf-note') });
      /* галочка «обновить в бронях: N» — только когда код сменился и есть куда обновлять */
      const syncUpd = () => { $('#gf-upd-row', m).hidden = !(g && g.main_current > 0 && codeId() !== (g.vip_code_id ?? null)); };
      const codeSel = $('#gf-code', m);
      if (codeSel) codeSel.onchange = syncUpd;   /* при создании батлером VIP-кода в форме нет */
      syncUpd();
      const codeUpdate = res => (res.updated_reservations ? html`<div data-code-update>VIP-код обновится в бронях: ${res.updated_reservations}</div>` : nothing);
      const flow = previewThenSave({ url: g ? `/api/stays/guests/${g.id}` : '/api/stays/guests', method: g ? 'PUT' : 'POST',
        body, out: () => $('#rf-preview-out', m), extra: codeUpdate });
      staysBindFoot(m, flow, onSaved, 'Гость сохранён', {
        onError(error) {
          if (!error.payload?.guest_revision) return false;
          const alert = $('#gf-conflict', m);
          alert.hidden = false;
          alert.textContent = error.message;
          $('[data-save]', m).disabled = true;
          const check = $('#rf-preview', m);
          if (check) check.disabled = true;
          alert.scrollIntoView({ block: 'nearest' });
          return true;
        },
      });
      const draw = () => {
        render(html`${dates.map((d, i) => html`<div class="sb-line">
          <input type="date" data-sd-date=${i} .value=${d.date || ''} @change=${e => { d.date = e.target.value; }}>
          <input data-sd-what=${i} .value=${d.what || ''} placeholder="день рождения, годовщина…" @change=${e => { d.what = e.target.value; }}>
          <button class="btn btn-sm btn-ghost" type="button" data-sd-del=${i} @click=${() => { dates.splice(i, 1); draw(); }}>×</button></div>`)}`, $('#gf-dates', m));
      };
      draw();
      $('#gf-sd-add', m).onclick = () => { dates.push({ date: '', what: '' }); draw(); };
    },
  });
}
