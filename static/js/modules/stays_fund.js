/* ══════════════════════════════════════════════════════════════════════
   «ШАХМАТКА» — экран Настроек «Фонд и категории» (спецификация
   docs/superpowers/specs/2026-10-26-stays-fund-versions-design.md §4, §10).
   Фонд хранится версиями с даты: экран показывает действующую версию, черновик
   или любую версию из истории; менять можно только черновик «с даты D».
   Каждая запись отправляет ID и ревизию открытого черновика. При конфликте фоновый
   снимок обновляется, а введённые данные остаются в форме.
   Файл фонда (§9): «Выгрузить фонд» — Excel на дату экрана; «Загрузить фонд» — черновиком
   с даты или, администратору (stays.reset) и пока шахматка не «в эксплуатации», начальной
   загрузкой «заменить всё» с предпросмотром и словом «ЗАМЕНИТЬ».
   Модуль на lit-html (ADR-0013, раздел 7): обработчики — в шаблонах, экран перерисовывается
   на месте.
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

import { openFundFeatures, fundFeatureStep } from './stays_fund_features.js';
import { fundDirectories, fundTreeStep } from './stays_fund_directories.js';
import { fundExcel } from './stays_fund_import.js';
import { fundSeriesView, mountFundSeries, openSelectedUnits, openFundSeries } from './stays_fund_series.js';
import { openHotelPlan } from './stays_views.js';
import { can } from '../app.js';
import { registerModule } from '../registry.js';
import {
  $, $$, api, closeModal, confirmDialog, dateRu, downloadBlob, loadGenerationFor,
  openModal, subscribeAuthContext, subscribeSessionRejection, toast,
} from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { checkField, fieldRow, optionView, selectField, textInput } from '../ui/form.js';
import { renderPreview, staysBindGatedFoot } from './stays_forms.js';
import { settingsGo, settingsPanelView } from './settings.js';
import { staysAddDays, staysToday } from './stays_values.js';

registerModule({ screens: { stays_fund: { render: renderStaysFund, icon: 'home' } } });

const FUND_STATUS = { draft: 'черновик', future: 'будущая', current: 'действует', archive: 'архив' };
const FUND_ENTITY = { unit: 'объект', group: 'узел', category: 'категория' };
const fundIcons = ['M3 11 12 3l9 8v10H3z M9 21v-8h6v8',
  'M3 21V5h12v16M15 10h6v11M7 9h4M7 13h4M7 17h4M2 21h20',
  'M12 3v5M5 14V9h14v5M2 14h6v6H2zM16 14h6v6h-6zM9 2h6v4H9z',
  'M3 19V5m0 12h18v3m0-3v-6H9v6M5 11h2v3H5z',
  'M5 2h10l4 4v16H5zM14 2v6h5M8 12h8m-8 4h8m-4-4v8',
  'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  'M20 12a8 8 0 1 1-5-7M8 11l4 4 9-10',
  'M5 12h14m-6-6 6 6-6 6',
  'M12 4v16M4 12h16',
  'M3 21l5-1L21 7l-4-4L4 16zM14 6l4 4',
  'M4 4l16 16M20 4 4 20',
  'M4 8h16v13H4zM8 8V5a4 4 0 0 1 8 0v3M12 13v3',
  'M5 14v6h14v-6M12 3v12m-5-5 5 5 5-5'];
const fundIcon = (id, width = 18) => html`<svg width=${width} height=${width} aria-hidden="true" viewBox="0 0 24 24"
  fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
  <path d=${fundIcons[id]}></path></svg>`;
const FUND_TABS = [
  ['home', 'Начало', fundHome, 0],
  ['directories', 'Типы и категории', fundDirectories, 1, 'categories'],
  ['tree', 'Структура отеля', fundTreeStep, 2, 'groups'],
  ['features', 'Особенности', fundFeatureStep, 8],
  ['add', 'Добавление номеров', fundAddStep, 3],
  ['excel', 'Импорт Excel', fundExcel, 4],
  ['units', 'Номерной фонд', fundUnitsTab, 5, 'units'],
  ['review', 'Проверка и публикация', fundReview, 6],
];
function fundHome({ snap }, editing, rerender, go, setView, manual) {
  const active = snap.units.length || snap.categories.length || snap.groups.length;
  return html`<div class="hero"><div class="stack">
    <div class="kicker">Гранд-отель　 /　 Номерной фонд</div>
    <h1>${active ? 'Ваш номерной фонд' : html`Создайте<br>номерной фонд`}</h1>
    <p>${active ? `У вас ${snap.categories.length} категорий, ${snap.groups.length} разделов и ${snap.units.length} номеров.`
      : 'Опишите, где расположены номера и к каким категориям они относятся. Перед публикацией вы увидите весь отель по этажам.'}</p>
    ${active ? html`<button class="primary" @click=${() => go(snap.units.length ? 'units' : snap.categories.length ? 'tree' : 'directories')}>Продолжить ${fundIcon(7)}</button>` : nothing}
    </div><img src="/static/icons/fund-hotel.svg" alt=""></div>
    <div class="miniMenu">${['Развёртка', 'План этажа', 'Территория'].map((name, i) =>
      html`<button @click=${openHotelPlan}>${fundIcon([1, 2, 0][i], 22)}<span>${name}<small>Будет позже</small></span></button>`)}</div>
    <div class="grid">
      <div class="choice card"><div class="icon">${fundIcon(1, 26)}</div><h2>Создать вручную</h2>
        <p>Добавляйте корпуса и этажи, создавайте номера по одному или сразу целыми диапазонами.</p>
        <button class="primary" id="fund-manual" @click=${manual}>${active ? 'Типы и категории' : 'Начать настройку'} ${fundIcon(7)}</button></div>
      <div class="choice card"><div class="icon">${fundIcon(4, 26)}</div><h2>Загрузить из Excel</h2>
        <p>Скачайте шаблон, заполните его и проверьте данные до добавления в схему отеля.</p>
        <button id="fund-upload" @click=${() => go('excel')}>Перейти к импорту ${fundIcon(7)}</button></div>
    </div>`;
}
const emptyFilters = () => ({ search: '', floor: '', category: '', flag: '' });
/* что открыто на экране: view — 'current' | 'draft' | id версии; node — узел дерева */
const initialFundUI = () => ({ view: null, node: null, tab: 'home', filters: emptyFilters(), picked: new Set(), host: null, data: null, drag: null });
const fundUI = initialFundUI();
const clearFundUI = () => Object.assign(fundUI, initialFundUI());
subscribeAuthContext(clearFundUI);
subscribeSessionRejection(clearFundUI);

/* ─────────────── данные ─────────────── */
function fundVersionStatus(v, versions, today) {
  if (v.status === 'draft') return 'draft';
  if (v.valid_from > today) return 'future';
  const cur = versions.filter(x => x.status === 'published' && x.valid_from <= today).slice(-1)[0];
  return cur && cur.id === v.id ? 'current' : 'archive';
}

async function fundLoad() {
  const versions = await api('/api/stays/fund/versions', { silent: true });
  const draft = versions.find(v => v.status === 'draft') || null;
  if ((fundUI.view === 'draft' && !draft) || (typeof fundUI.view === 'number' && !versions.some(v => v.id === fundUI.view))) {
    fundUI.view = null;
  }
  if (fundUI.view == null) fundUI.view = draft ? 'draft' : 'current';
  const query = fundUI.view === 'current' ? 'date=' + staysToday()
    : 'version_id=' + (fundUI.view === 'draft' ? draft.id : fundUI.view);
  const [dicts, snap, draftSnap, diff] = await Promise.all([
    api('/api/stays/fund', { silent: true }),
    api('/api/stays/fund/snapshot?' + query, { silent: true }),
    /* rev черновика нужен плашке (публикация, дата), даже когда на экране другая версия */
    draft && fundUI.view !== 'draft' ? api('/api/stays/fund/snapshot?version_id=' + draft.id, { silent: true }) : null,
    draft ? api('/api/stays/fund/draft/diff', { silent: true }) : null,
  ]);
  const loadedDraft = draftSnap || (draft ? snap : null);
  if (draft && loadedDraft.version.status === 'draft') Object.assign(draft, loadedDraft.version);
  return { versions, draft, dicts, snap, draftSnap: loadedDraft, diff };
}

/* Форма сохраняет привязку к снимку, с которым была открыта. */
function fundWrite(draft, method, url, body = {}) {
  const target = { draft_id: draft.id, rev: draft.rev };
  return method === 'DELETE'
    ? api(`${url}?${new URLSearchParams(target)}`, { method })
    : api(url, { method, body: { ...body, ...target } });
}
function staleDraft(error) { return error.payload?.code === 'stale_fund_draft'; }
function fundFail(e) {
  toast(e.message, 'err');
  if (!staleDraft(e)) return false;
  if (fundUI.host?.isConnected) renderStaysFund(fundUI.host);
  return true;
}

/* форма-модалка экрана: save(m) пишет; после записи — закрыть и onSaved */
function fundForm(title, body, save, onSaved, mountForm) {
  openModal({
    title, body: html`${body}<p class="sp-warn" data-fund-conflict role="alert" hidden></p>`,
    footer: html`<button class="btn btn-ghost" data-close @click=${closeModal}>Отмена</button><button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      const saveButton = $('[data-save]', m);
      saveButton.onclick = async () => {
        try { await save(m); if (saveButton.isConnected) closeModal(); onSaved(); }
        catch (e) {
          if (staleDraft(e) && saveButton.isConnected) {
            saveButton.disabled = true;
            const message = $('[data-fund-conflict]', m);
            message.textContent = e.message;
            message.hidden = false;
          }
          fundFail(e);
        }
      };
      if (mountForm) mountForm(m);
    },
  });
}

/* ─────────────── подписи ─────────────── */
function fundGroupTitle(snapshot, gid) {
  const g = snapshot.groups.find(x => x.id === gid);
  if (!g) return '';
  const byId = Object.fromEntries(snapshot.groups.map(x => [x.id, x.title]));
  return g.path.map(id => byId[id]).filter(Boolean).join(' / ');
}
function fundGroupOptions(snapshot, exclude = null) {
  /* exclude — узел и его потомки (родителем узла их выбрать нельзя: цикл) */
  return [['', '— без узла'], ...snapshot.groups
    .filter(g => exclude == null || !g.path.includes(exclude))
    .map(g => [g.id, fundGroupTitle(snapshot, g.id)])
    .sort((a, b) => a[1].localeCompare(b[1], 'ru'))];
}
const fundKindTitle = (snapshot, id) => snapshot.kinds.find(k => k.id === id)?.title || `#${id}`;
const fundCatOptions = snapshot => snapshot.categories.map(c => [c.id, `${c.code} · ${c.title}`]);
const fundId = id => html`<small class="muted">${`#${id}`}</small>`;
const fundSwatch = f => html`<span class="stays-swatch" style=${`background:${f.color}`} title=${f.title}></span>`;
const fundNum = v => (v === '' || v == null ? null : Number(v));
/* список вариантов [значение, подпись] для select с обработчиком */
const fundOptions = (options, value) => options.map(([v, t]) => optionView(v, t, value));

/* что изменилось в черновике — строками для плашки и предпросмотра */
function fundDiffLines(diff, snapshot) {
  if (!diff) return [];
  const cat = id => snapshot.categories.find(c => c.id === id)?.code || `#${id}`;
  const grp = id => (id == null ? 'без узла' : fundGroupTitle(snapshot, id) || `#${id}`);
  const unitLabel = id => snapshot.units.find(u => u.id === id)?.label || `#${id}`;
  const flagTitle = id => snapshot.flags.find(f => f.id === id)?.title || `#${id}`;
  const kind = id => fundKindTitle(snapshot, id);
  const show = { linked_unit_id: id => id == null ? '—' : unitLabel(id), category_id: cat, group_id: grp, parent_id: grp, kind_id: kind };
  const names = { area: 'площадь, м²', bedrooms: 'спален', capacity: 'вместимость', linked_unit_id: 'смежный объект',
    label: 'обозначение', category_id: 'категория', group_id: 'узел', floor: 'этаж', code: 'код',
    title: 'название', kind_id: 'вид', weight: 'вес', escorted: 'сопровождение', sort_order: 'порядок', parent_id: 'родитель' };
  const fields = e => Object.keys(e.after).filter(k => JSON.stringify(e.before[k]) !== JSON.stringify(e.after[k]))
    .map(k => `${names[k] || k}: ${(show[k] || String)(e.before[k])} → ${(show[k] || String)(e.after[k])}`).join(', ');
  const line = (what, name, e, female) => {
    if (e.kind === 'added') return `${what} ${name} — ${female ? 'новая' : 'новый'}${e.from?.length ? ` из ${e.from.join(', ')}` : ''}`;
    if (e.kind === 'retired') return `${what} ${name} — ${female ? 'выведена' : 'выведен'}`;
    return `${what} ${name}: ${fields(e)}`;
  };
  return [
    ...diff.units.map(e => line('Объект', (e.after.label || e.before.label), e)),
    ...diff.categories.map(e => line('Категория', (e.after.code || e.before.code), e, true)),
    ...diff.groups.map(e => line('Узел', (e.after.title || e.before.title), e)),
    ...diff.flags.map(e => {
      const on = e.after.flags.filter(f => !e.before.flags.includes(f)).map(f => '+' + flagTitle(f));
      const off = e.before.flags.filter(f => !e.after.flags.includes(f)).map(f => '−' + flagTitle(f));
      return `Флаги объекта ${unitLabel(e.id)}: ${[...on, ...off].join(', ')}`;
    }),
  ];
}

/* ─────────────── дерево ─────────────── */
/* перетаскивание: событие dragover/dragleave/drop для узла или щели; act(id) — что сделать с
   перетащенным узлом. Вне черновика (editable = false) не делает ничего. */
function fundDropEvents(editable, act, rerender) {
  return {
    over: e => { if (editable && fundUI.drag != null) { e.preventDefault(); e.currentTarget.classList.add('drop'); } },
    leave: e => e.currentTarget.classList.remove('drop'),
    drop: async e => {
      if (!editable) return;
      e.preventDefault();
      e.currentTarget.classList.remove('drop');
      const id = fundUI.drag;
      fundUI.drag = null;
      if (id == null) return;
      try { await act(id); await rerender(); toast('Дерево изменено'); }
      catch (err) { if (!fundFail(err)) rerender(); }
    },
  };
}

/* editable — черновик: узлы перетаскиваются; на узел — стать его подузлом, в щель между
   соседями — встать на это место (data-fund-gap: родитель, data-fund-before: перед кем) */
function staysFundTree(snapshot, selectedId, editable, rerender) {
  const kids = {};
  snapshot.groups.forEach(g => { (kids[g.parent_id ?? 'root'] ||= []).push(g); });
  const count = id => snapshot.units.filter(u => u.path.includes(id)).length;
  const node = (id, title, n, depth, escorted = false) => {
    const target = id ?? null;
    const draggable = editable && id != null;
    const ev = fundDropEvents(editable, drag => (drag === target ? Promise.resolve() : fundMoveGroup(snapshot, drag, target, undefined)), rerender);
    return html`<button class=${`fund-node${target === (selectedId ?? null) ? ' active' : ''}`}
      data-fund-node=${id ?? ''} draggable=${draggable ? 'true' : nothing} style=${`padding-left:${8 + depth * 14}px`}
      @click=${() => { fundUI.node = target; fundUI.filters = emptyFilters(); fundUI.picked.clear(); rerender(); }}
      @dragstart=${e => {
        if (!draggable) return;
        fundUI.drag = id;
        if (e.dataTransfer) { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(id)); }
      }}
      @dragend=${() => { fundUI.drag = null; }}
      @dragover=${ev.over} @dragleave=${ev.leave} @drop=${ev.drop}>${title} <small class="muted">${n}</small>${escorted
      ? html` <span class="badge ok" title="с сопровождением">с сопровождением</span>` : nothing}</button>`;
  };
  const gap = (pid, before, depth) => {
    if (!editable) return nothing;
    const parent = pid === 'root' ? null : pid;
    const ev = fundDropEvents(editable, drag => fundMoveGroup(snapshot, drag, parent, before ?? null), rerender);
    return html`<div class="fund-gap" data-fund-gap=${pid === 'root' ? '' : pid} data-fund-before=${before ?? ''}
      style=${`margin-left:${8 + depth * 14}px`} @dragover=${ev.over} @dragleave=${ev.leave} @drop=${ev.drop}></div>`;
  };
  const walk = (pid, depth) => [
    ...(kids[pid] || []).map(g => html`${gap(pid, g.id, depth)}${node(g.id, g.title, count(g.id), depth, g.escorted)}${walk(g.id, depth + 1)}`),
    (kids[pid] || []).length ? gap(pid, null, depth) : nothing,
  ];
  return html`<div class="fund-tree">${node(null, 'Весь фонд', snapshot.units.length, 0)}${walk('root', 0)}</div>`;
}

/* перенос узла перетаскиванием: parent — новый родитель (null — корень), before — перед каким
   узлом встать (null — в конец). Порядок соседей пересчитывается шагом 10; пишутся только
   изменившиеся узлы, каждый — записью черновика с rev. Цикл отклонит сервер (422 → тост). */
async function fundMoveGroup(snapshot, id, parent, before) {
  const g = snapshot.groups.find(x => x.id === id);
  if (!g || id === before) return;
  const siblings = snapshot.groups.filter(x => (x.parent_id ?? null) === parent && x.id !== id);
  const at = before == null ? siblings.length : Math.max(0, siblings.findIndex(x => x.id === before));
  const order = before === undefined ? null : [...siblings.slice(0, at), g, ...siblings.slice(at)];
  const writes = [];
  if (order) {
    order.forEach((x, i) => {
      const sort = (i + 1) * 10;
      if (x.id === id || x.sort_order !== sort) writes.push({ g: x, parent: x.id === id ? parent : x.parent_id ?? null, sort });
    });
  } else {
    const last = siblings.reduce((m, x) => Math.max(m, x.sort_order), 0);
    writes.push({ g, parent, sort: last + 10 });
  }
  /* сначала сам узел: если сервер отклонит (цикл), соседей не трогаем */
  writes.sort((a, b) => (b.g.id === id) - (a.g.id === id));
  const draft = { ...snapshot.version };
  for (const w of writes) {
    const result = await fundWrite(draft, 'PUT', `/api/stays/fund/draft/groups/${w.g.id}`, { title: w.g.title, parent_id: w.parent, sort_order: w.sort });
    draft.rev = result.rev;
  }
}

/* ─────────────── экран ─────────────── */
function fundSeriesButtons(snap, rerender) {
  return html`<button class="btn btn-sm" id="fund-series" @click=${() => openFundSeries(snap, rerender, 'create')}>Создать серию</button>
    <button class="btn btn-sm" id="fund-copy" @click=${() => openFundSeries(snap, rerender, 'copy')}>Скопировать этаж</button>
    <button class="btn btn-sm" id="fund-assign" @click=${() => openFundSeries(snap, rerender, 'assign')}>Массовое назначение</button>`;
}

function fundAddStep({ snap }, editing, rerender, go) {
  if (editing) return html`${fundSeriesView(snap, go)}
    <button id="fund-unit-add" @click=${() => openFundUnitForm(null, snap, rerender)}>+ Один номер</button>`;
  return html`<div class="card empty"><h2>Добавление номеров</h2>
    <p>Для изменения номеров откройте черновик или выберите «Изменить с даты…».</p></div>`;
}

function fundEscort(snap, unit) {
  return snap.categories.some(c => c.id === unit.category_id && c.escorted) ||
    snap.groups.some(g => g.escorted && unit.path?.includes(g.id));
}

function fundReview(data, editing, rerender) {
  const { snap } = data;
  const flags = new Map(snap.flags.map(f => [f.id, f]));
  const issues = [];
  for (const u of snap.units) {
    for (const g of snap.flag_groups || []) {
      const count = u.flags.filter(id => flags.get(id)?.group_id === g.id).length;
      if ((g.required && !count) || (!g.multiple && count > 1)) {
        issues.push(html`<li>${u.label} · ${g.title} — ${count ? 'оставьте один вариант' : 'выберите особенность'}
          ${editing ? html`<button class="btn btn-sm" data-fund-fix=${u.id}
            @click=${() => openFundUnitForm(u, snap, rerender)}>Исправить</button>` : nothing}</li>`);
      }
    }
  }
  const stats = [['Номеров', snap.units.length], ['Категорий', snap.categories.length],
    ['Разделов', snap.groups.length], ['С батлером', snap.units.filter(u => fundEscort(snap, u)).length]];
  return html`<div class="section"><h1>Проверка и публикация</h1>
    <p>Перед публикацией проверьте состав фонда и влияние изменений на бронирования.</p></div>
    <div class="stats">${stats.map(([title, value]) => html`<div class="box stat"><small>${title}</small><div class="big">${value}</div></div>`)}</div>
    <section class="card stack" id="fund-review">
    <h2>Состав фонда</h2>
    <table><thead><tr><th>Категория</th><th>Тип</th><th>Номеров</th></tr></thead>
      <tbody>${snap.categories.map(c => html`<tr><td>${c.title}</td><td>${fundKindTitle(snap, c.kind_id)}</td>
        <td>${snap.units.filter(u => u.category_id === c.id).length}</td></tr>`)}</tbody></table>
    ${snap.units.some(u => u.group_id == null) ? html`<p class="note">Без раздела · ${snap.units.filter(u => u.group_id == null).length}. Это допустимо для единого корпуса.</p>` : nothing}
    ${issues.length ? html`<ul class="note">${issues}</ul>` : html`<p class="note ok">${snap.units.length
      ? 'Ошибок выбора особенностей нет.' : 'В этой версии нет объектов.'}</p>`}
    ${editing ? html`<button class="btn btn-primary" ?disabled=${!!issues.length}
      @click=${() => openFundPublish(data, rerender)}>Проверить брони и перейти к публикации с ${dateRu(snap.version.valid_from)}</button>` : nothing}
  </section>`;
}

async function renderStaysFund(host) {
  fundUI.host = host;
  const fresh = loadGenerationFor(host);          // переключение версий подряд: запоздавший ответ не рисуем
  const data = await fundLoad();
  if (!fresh()) return;
  if (fundUI.data?.snap.version?.id !== data.snap.version?.id) {
    fundUI.filters = emptyFilters();
    fundUI.picked.clear();
  }
  fundUI.data = data;
  drawStaysFund(host, data);
}

function drawStaysFund(host, data) {
  const { versions, draft, snap, diff } = data;
  const editing = fundUI.view === 'draft';
  const draftVersion = data.draftSnap?.version;
  if (fundUI.node != null && !snap.groups.some(g => g.id === fundUI.node)) fundUI.node = null;
  const today = staysToday();
  const rerender = () => renderStaysFund(host);
  const status = v => FUND_STATUS[fundVersionStatus(v, versions, today)];
  const viewOpts = [['current', 'Действующая версия'], ...(draft ? [['draft', `Черновик с ${dateRu(draft.valid_from)}`]] : []),
    ...versions.filter(v => v.status === 'published').map(v => [`v:${v.id}`, `Версия с ${dateRu(v.valid_from)} · ${status(v)}`])];
  const viewValue = typeof fundUI.view === 'number' ? `v:${fundUI.view}` : fundUI.view;
  const lines = fundDiffLines(diff, data.draftSnap);
  const step = FUND_TABS.findIndex(([id]) => id === fundUI.tab);
  const next = FUND_TABS[step + (fundUI.tab === 'add' ? 2 : 1)];
  const back = FUND_TABS[step - (fundUI.tab === 'units' ? 2 : 1)];
  const activeTab = step < 0 ? fundFlagsTab : FUND_TABS[step][2];
  const go = id => {
    fundUI.tab = id;
    $('.fund-v2', host).scrollTop = 0;
    return rerender();
  };

  const onView = e => {
    const v = e.target.value;
    fundUI.view = v.startsWith('v:') ? Number(v.slice(2)) : v;
    fundUI.picked.clear();
    rerender();
  };
  const openVersion = id => { fundUI.view = draft && draft.id === id ? 'draft' : id; rerender(); };
  const deleteDraft = () => confirmDialog('Удалить черновик фонда?', 'Все изменения черновика пропадут.', async () => {
    try {
      await api(`/api/stays/fund/versions/${draftVersion.id}?rev=${draftVersion.rev}`, { method: 'DELETE' });
      toast('Черновик удалён');
      fundUI.view = null;
      rerender();
    } catch (e) { fundFail(e); }
  }, 'Удалить');
  const deleteVersion = v => v.status === 'draft' ? deleteDraft() : openFundVersionDelete(v, rerender);
  const exportFund = () => {
    const v = typeof fundUI.view === 'number' ? versions.find(x => x.id === fundUI.view) : null;
    const day = v ? v.valid_from : staysToday();
    downloadBlob(`/api/stays/fund/export?date=${day}`, `fund-${day}.xlsx`);
  };
  const toggleProd = e => {
    const prod = e.target;
    const on = prod.checked;
    prod.checked = !on;                         // до подтверждения — прежнее положение
    confirmDialog(on ? 'Шахматка в эксплуатации?' : 'Снять «в эксплуатации»?',
      on ? 'Начальная загрузка («заменить всё») станет недоступна. Снять отметку может только администратор.'
        : 'Снова станет доступна начальная загрузка, которая удаляет все брони, гостей и фонд.',
      async () => {
        try {
          await api('/api/stays/fund/in-production', { method: 'PUT', body: { value: on } });
          toast(on ? 'Шахматка в эксплуатации' : 'Отметка «в эксплуатации» снята');
          rerender();
        } catch (err) { toast(err.message, 'err'); }
      }, on ? 'Включить' : 'Снять', !on);
  };
  const newDraft = (tab = fundUI.tab) => fundForm('Изменить фонд с даты',
    html`${fieldRow('С даты', textInput('fd-date', staysAddDays(staysToday(), 1), 'date'))}${fieldRow('Примечание', textInput('fd-note'))}`,
    async m => {
      await api('/api/stays/fund/draft', { method: 'POST', body: { valid_from: $('#fd-date', m).value, note: $('#fd-note', m).value } });
      toast('Черновик открыт');
      fundUI.tab = tab;
      fundUI.view = 'draft';
    }, rerender);
  const draftDate = () => fundForm('Дата черновика',
    fieldRow('С даты', textInput('fd-date', draft.valid_from, 'date')),
    async m => { await fundWrite(draftVersion, 'PATCH', '/api/stays/fund/draft', { valid_from: $('#fd-date', m).value }); toast('Дата черновика изменена'); },
    rerender);
  const retireNode = node => {
    confirmDialog('Вывести узел из фонда?', 'Нельзя, пока в узле есть объекты или подузлы.', async () => {
      try {
        await fundWrite(snap.version, 'DELETE', `/api/stays/fund/draft/groups/${node}`);
        if (fundUI.node === node) fundUI.node = null;
        toast('Узел выведен');
        rerender();
      } catch (e) { fundFail(e); }
    }, 'Вывести');
  };

  const setNode = id => {
    fundUI.node = id;
    fundUI.filters = emptyFilters();
    fundUI.picked.clear();
  };
  const actions = {
    node: fundUI.node, move: fundMoveGroup, fail: fundFail, mark: fundMark, retireNode,
    select(id) { setNode(id); rerender(); },
    rooms(id) { setNode(id); go('add'); },
    group: (group, parent) => openFundGroupForm(group, snap, rerender, parent),
    kind: item => fundKindForm(item, rerender),
    category: item => fundCategoryForm(item, data, rerender),
    newDraft: draft ? null : () => newDraft(),
    retireCategory: c => confirmDialog('Вывести категорию?', 'Нельзя, пока в черновике есть её объекты.', async () => {
      try {
        await fundWrite(snap.version, 'DELETE', `/api/stays/fund/draft/categories/${c.id}`);
        toast('Категория выведена');
        rerender();
      } catch (e) { fundFail(e); }
    }, 'Вывести'),
  };
  const manual = () => {
    if (draft) fundUI.view = 'draft';
    go('directories');
  };
  render(html`<div class="fund-v2">
    <header><div class="between"><div class="row">
      <div class="brand row"><svg viewBox="0 0 36 36" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
        <path d="M3 29h30M5 25h26a13 13 0 0 0-26 0ZM18 12V9M15 8h6M10 21q1-5 6-6"/>
        <circle cx="18" cy="18" r="17" opacity=".35"/></svg> Батлер Сервис</div><small class="hide">НОМЕРНОЙ ФОНД</small></div>
      <button class="demo" @click=${() => settingsGo('overview')}>← Настройки</button></div></header>
    <div class="crumb"><div class="between">
      <div><span class="trail">Настройки　/　Номерной фонд　/　</span><b>${step < 0 ? 'Флаги объектов' : FUND_TABS[step][1]}</b></div>
      <div class="row"><label class="field fund-view"><select aria-label="Фонд на дату" id="fund-view" @change=${onView}>${fundOptions(viewOpts, viewValue)}</select></label>
      ${draft ? nothing : html`<button id="fund-new-draft" @click=${() => newDraft()}>Изменить с даты…</button>`}
      <button data-fund-tab="flags" @click=${() => go('flags')}>Флаги объектов</button>
      </div></div>
      <details id="fund-tools" ><summary>Версии и действия</summary><div class="stack card fund-tools"><div class="row">
      <button class="btn btn-sm" id="fund-flags-dict"  @click=${openFundFlagsDict}>Флаги объектов (справочник)</button>
      <button type="button" class="btn btn-sm" aria-haspopup="dialog" @click=${openHotelPlan}>Визуальный редактор</button>
      <button class="btn btn-sm" id="fund-export" @click=${exportFund}>Выгрузить фонд</button>
      ${can('stays.reset') ? html`<label class="chk"><input id="fund-in-prod" type="checkbox" .checked=${!!data.dicts.in_production} @change=${toggleProd}> Шахматка в эксплуатации</label>` : nothing}</div>
    ${draft ? html`<div class="dict-banner gold fund-draft-bar" id="fund-draft-bar"><span>✎</span>
      <div class="fund-draft-text">Черновик фонда с <b>${dateRu(draft.valid_from)}</b> · изменений: ${lines.length}
        ${lines.length ? html`<details><summary>список изменений</summary><ul>${lines.map(l => html`<li>${l}</li>`)}</ul></details>` : nothing}</div>
      <div class="fund-draft-actions">
        ${editing ? nothing : html`<button class="btn btn-sm" id="fund-draft-open" @click=${() => { fundUI.view = 'draft'; rerender(); }}>Открыть черновик</button>`}
        <button class="btn btn-sm btn-ghost" id="fund-draft-date" @click=${draftDate}>Сменить дату…</button>
        <button class="btn btn-sm" id="fund-preview" @click=${() => openFundPublish(data, rerender)}>Предпросмотр</button>
        <button class="btn btn-sm btn-primary" id="fund-publish" @click=${() => openFundPublish(data, rerender)}>Опубликовать</button>
        <button class="btn btn-sm btn-ghost" id="fund-draft-del" @click=${deleteDraft}>Удалить</button></div></div>`
    : html`<div class="dict-banner"><span>ℹ</span><span>Фонд только показывается; чтобы изменить его — «Изменить с даты…»</span></div>`}
    ${settingsPanelView('История версий', html`<div class="table-wrap" tabindex="0" id="fund-history"><table class="data">
      <thead><tr><th>С даты</th><th>Статус</th><th>Автор</th><th>Примечание</th><th></th></tr></thead>
      <tbody>${versions.slice().reverse().map(v => {
        const st = fundVersionStatus(v, versions, today);
        return html`<tr data-fund-ver=${v.id}><td><b>${dateRu(v.valid_from)}</b> ${fundId(v.id)}</td>
          <td><span class=${`badge ${st === 'current' ? 'ok' : st === 'archive' ? 'muted' : 'warn'}`}>${FUND_STATUS[st]}</span></td>
          <td>${v.author || '—'}</td><td>${v.note || ''}</td>
          <td class="num"><button class="btn btn-sm btn-ghost" data-fund-open=${v.id} @click=${() => openVersion(v.id)}>Открыть</button>
            ${st === 'draft' || st === 'future' ? html`<button class="btn btn-sm btn-ghost" data-fund-vdel=${v.id} @click=${() => deleteVersion(v)}>Удалить</button>` : nothing}</td></tr>`;
      })}</tbody></table></div>`)}
      </div></details></div>
    <div class="fund-content">
      <nav aria-label="Настройка отеля"><div class="kicker">Настройка отеля</div>
      ${FUND_TABS.map(([id, title, , icon, key], i) => html`
        ${id === 'units' ? html`<hr>` : nothing}
        <button class=${step === i ? 'active' : ''} aria-current=${step === i ? 'page' : nothing}
          data-fund-tab=${id} @click=${() => go(id)}>${fundIcon(icon)}${title}
          ${key && snap[key].length ? html`<b>${snap[key].length}</b>` : nothing}</button>`)}
      </nav>
      <section class="fill stack" id="fund-tab-body">
        ${step < 0 ? html`      <div class="panel fund-side"><h3 class="panel-title">Дерево ${editing
        ? html`<button class="btn btn-sm btn-ghost" id="fund-node-add" title="Новый узел внутри выбранного" @click=${() => openFundGroupForm(null, snap, rerender)}>+</button>` : nothing}</h3>
        ${staysFundTree(snap, fundUI.node, editing, rerender)}
        ${editing ? html`<p class="hint">Перетащите узел на другой — станет его подузлом; между узлами — сменит порядок.</p>` : nothing}
        ${editing && fundUI.node != null ? html`<div class="sb-line fund-node-actions">
          <button class="btn btn-sm btn-ghost" id="fund-node-edit" @click=${() => openFundGroupForm(snap.groups.find(g => g.id === fundUI.node), snap, rerender)}>Изменить узел</button>
          <button class="btn btn-sm btn-ghost" id="fund-node-retire" @click=${() => retireNode(fundUI.node)}>Вывести узел</button></div>` : nothing}</div>
` : nothing}
        ${activeTab(data, editing, rerender, ['directories', 'tree'].includes(fundUI.tab) ? actions : go, value => { fundUI.view = value; }, manual)}
        ${step > 0 ? html`<div class="fund-pages">
          <button class="ghost" id="fund-back" @click=${() => go(back[0])}>← Назад</button>
          ${next ? html`<button class="primary" id="fund-next"
            @click=${() => go(next[0])}>Далее · ${next[1]} →</button>` : nothing}
        </div>` : nothing}
      </section>
    </div></div>`,
  mount(host));
  if (editing && fundUI.tab === 'add') mountFundSeries(host, snap, () => go('units'), fundUI.node);
  /* Сверяем переключатель по значению, поскольку пользователь мог выбрать другой пункт,
     а атрибут selected остаётся прежним. */
  $('#fund-view', host).value = viewValue;
}

/* объекты выбранного узла (и всех его подузлов); в черновике — и выведенные из него */
function fundScopeUnits(data, editing) {
  const { snap, diff } = data;
  const inNode = path => fundUI.node == null || path.includes(fundUI.node);
  const units = snap.units.filter(u => inNode(u.path));
  if (!editing || !diff) return units;
  const pathOf = gid => snap.groups.find(g => g.id === gid)?.path || [];
  const gone = diff.units.filter(e => e.kind === 'retired')
    .map(e => ({ id: e.id, ...e.before, path: pathOf(e.before.group_id), retired: true }))
    .filter(u => inNode(u.path));
  return [...units, ...gone];
}
function fundUnitMarks(data) {
  const marks = {};
  if (!data.diff) return marks;
  data.diff.flags.forEach(e => { marks[e.id] = { kind: 'changed' }; });
  data.diff.units.forEach(e => { marks[e.id] = e; });
  return marks;
}
/* пометка черновика: e — запись diff ({kind, from}); female — «новая / выведена / изменена» */
function fundMark(e, since, female = false) {
  if (!e) return nothing;
  const [added, retired, changed] = female ? ['новая', 'выведена', 'изменена'] : ['новый', 'выведен', 'изменён'];
  const from = e.from?.length ? ` · из ${e.from.join(', ')}` : '';
  if (e.kind === 'added') return html`<span class="badge info">с ${since} · ${added}${from}</span>`;
  if (e.kind === 'retired') return html`<span class="badge muted">${retired} с ${since}</span>`;
  if (e.kind === 'changed') return html`<span class="badge warn">с ${since} · ${changed}</span>`;
  return nothing;
}

function openFundUnitCard(snap, unit, category, linked, indicator) {
  openModal({
    title: 'Номер ' + unit.label,
    body: html`<div class="stack">
      <p>${fundGroupTitle(snap, unit.group_id) || 'Весь отель'} · ${unit.floor ? 'Этаж ' + unit.floor : 'Без этажа'}</p>
      <strong>${category.title}</strong>
      <div class="row">${unit.flags.map(id => indicator(id, true))}</div>
      <p>Батлер · ${fundEscort(snap, unit) ? 'Да' : 'Нет'} · Вес ${category.weight}</p>
      <p>Площадь ${unit.area ?? '—'} м² · Спален ${unit.bedrooms ?? '—'} · Гостей ${unit.capacity ?? '—'}</p>
      ${linked ? html`<p>Соединён с ${linked.label}</p>` : nothing}
    </div>`,
    footer: html`<button class="btn btn-primary" data-close @click=${closeModal}>Закрыть</button>`,
  });
}

function fundUnitsTab(data, editing, rerender, go) {
  const { snap } = data;
  const cats = new Map(snap.categories.map(c => [c.id, c]));
  const flags = Object.fromEntries(snap.flags.map(f => [f.id, f]));
  const groups = new Map((snap.flag_groups || []).map(g => [g.id, g]));
  const all = fundScopeUnits(data, editing);
  const filters = fundUI.filters;
  const floors = [...new Set(all.map(u => u.floor || ''))].sort((a, b) => a.localeCompare(b, 'ru', { numeric: true }));
  const update = values => {
    Object.assign(filters, values);
    fundUI.picked.clear();
    drawStaysFund(fundUI.host, data);
  };
  const select = (key, options) => html`<select id=${'fund-' + key} @change=${e => update({ [key]: e.target.value })}>
    ${fundOptions(options, filters[key])}</select>`;
  const search = filters.search.trim().toLocaleLowerCase('ru');
  const units = all.filter(u =>
    (!filters.floor || (u.floor || '') === filters.floor) &&
    (!filters.category || u.category_id === Number(filters.category)) &&
    (!filters.flag || u.flags?.includes(Number(filters.flag))) &&
    (!search || [u.label, cats.get(u.category_id)?.code, cats.get(u.category_id)?.title, fundGroupTitle(snap, u.group_id), u.floor,
      ...(u.flags || []).map(id => flags[id]?.title)].join(' ').toLocaleLowerCase('ru').includes(search)));
  const byFloor = Map.groupBy(units, u => u.retired ? null : u.floor || '');
  const sections = [...floors, null].filter(f => byFloor.has(f));
  const indicator = (id, showAll) => {
    const flag = flags[id];
    if (!flag) return nothing;
    const group = groups.get(flag.group_id);
    if (!group) return html`${fundSwatch(flag)} ${flag.title} `;
    return showAll || group.show ? html`<span class="badge" title=${group.title}>${fundSwatch(group)} ${group.symbol} ${flag.title}</span> ` : nothing;
  };

  const marks = editing ? fundUnitMarks(data) : {};
  const since = data.draft ? dateRu(data.draft.valid_from).slice(0, 5) : '';
  const unitOf = new Map(snap.units.map(u => [u.id, u]));
  // До обновления кнопок пользователь уже может снять отметку.
  const selected = () => units.filter(u => !u.retired && fundUI.picked.has(u.id));
  const picked = selected().length;
  const choose = predicate => {
    fundUI.picked = new Set(units.filter(u => !u.retired && predicate(u)).map(u => u.id));
    drawStaysFund(fundUI.host, data);
  };
  const odd = u => /[13579]$/.test(u.label);
  const finish = () => {
    fundUI.picked.clear();
    rerender();
  };
  const pick = (e, id) => { (e.target.checked ? fundUI.picked.add(id) : fundUI.picked.delete(id)); rerender(); };
  const retire = u => confirmDialog(`Вывести объект ${u.label || ''}?`, 'Объект уйдёт из фонда с даты черновика.', async () => {
    try { await fundWrite(snap.version, 'DELETE', `/api/stays/fund/draft/units/${u.id}`); toast('Объект выведен'); rerender(); }
    catch (e) { fundFail(e); }
  }, 'Вывести');
  return html`<div class="between"><h1>Номерной фонд</h1>
    <div class="row"><button @click=${() => go('excel')}>${fundIcon(12)} Excel</button>
    ${editing ? html`<button class="primary" @click=${() => go('add')}>+ Номера</button>` : nothing}</div></div>
    <div class="row"><button class="primary" aria-current="page">${fundIcon(5)} Таблица</button>
      ${['Развёртка', 'План этажа', 'Территория'].map((name, i) =>
        html`<button @click=${openHotelPlan}>${fundIcon([1, 2, 0][i])}${name}</button>`)}</div>
    <div class="card stack"><div class="between">
      <select aria-label="Раздел отеля" @change=${e => { fundUI.node = fundNum(e.target.value); update(emptyFilters()); }}>
        ${fundOptions([['', 'Весь отель'], ...snap.groups.map(g => [g.id, fundGroupTitle(snap, g.id)])], fundUI.node)}</select>
      <small>Найдено · ${units.filter(u => !u.retired).length}</small></div><div class="fund-filters">
      ${fieldRow('Поиск', html`<input id="fund-search" type="search" placeholder="Номер, узел, особенность"
        .value=${filters.search} @input=${e => update({ search: e.target.value })}>`)}
      ${fieldRow('Этаж', select('floor', [['', 'Все этажи'], ...floors.filter(Boolean).map(f => [f, f])]))}
      ${fieldRow('Категория', select('category', [['', 'Все категории'], ...fundCatOptions(snap)]))}
      ${fieldRow('Особенность', select('flag', [['', 'Все особенности'], ...snap.flags.map(f => [f.id, f.title])]))}
      <button class="btn btn-sm btn-ghost" id="fund-reset-filters" @click=${() => update(emptyFilters())}>Сбросить</button>
    </div>
    ${editing ? html`<div class="sb-toolbar">
      <details class="fund-pick-menu">
        <summary>Выбрать несколько</summary>
        <div class="row">
          <button @click=${() => choose(() => true)}>Все</button>
          <button @click=${() => choose(u => !odd(u))}>Чётные</button>
          <button @click=${() => choose(odd)}>Нечётные</button>
          <button class="ghost" @click=${e => { e.target.closest('details').open = false; finish(); }}>Завершить выбор</button>
        </div>
      </details>
      <details class="fund-pick-menu">
        <summary>Операции с сериями</summary>
        <div class="row">${fundSeriesButtons(snap, rerender)}</div>
      </details>
      <button class="btn btn-sm btn-primary" id="fund-unit-add" @click=${() => openFundUnitForm(null, snap, rerender)}>+ Объект</button>
      <button class="btn btn-sm" id="fund-edit-selected" ?disabled=${!picked}
        @click=${() => openSelectedUnits(snap, selected().map(u => u.id), rerender, finish)}>Изменить выбранные (${picked})</button>
      <button class="btn btn-sm" id="fund-merge"  ?disabled=${picked < 2}
        @click=${() => openFundMergeForm(selected().map(u => u.id), snap, rerender)}>Объединить (${picked})</button>
      <button class="btn btn-sm" id="fund-move" ?disabled=${picked < 1}
        @click=${() => fundMoveForm(selected(), snap, rerender)}>Сменить узел…</button></div>` : nothing}
    <div class="table-wrap" tabindex="0" style="max-height:520px"><table class="data">
      <thead><tr>${editing ? html`<th></th>` : nothing}<th>Номер</th><th>Категория</th><th>Расположение</th><th>Этаж</th><th>Особенности</th><th>Батлер</th><th></th></tr></thead>
      <tbody>${units.length ? sections.map(f => html`
        <tr class="fund-floor-row"><th colspan=${editing ? 8 : 7}>${f === null ? 'Выведенные номера' : f ? 'Этаж ' + f : 'Без этажа'} · ${byFloor.get(f).length}</th></tr>
        ${byFloor.get(f).map(u => html`<tr data-fund-unit=${u.id} class=${u.retired ? 'fund-retired' : ''}>
        ${editing ? html`<td>${u.retired ? nothing : html`<input type="checkbox" aria-label=${'Выбрать номер ' + u.label} data-fund-pick=${u.id} .checked=${fundUI.picked.has(u.id)} @change=${e => pick(e, u.id)}>`}</td>` : nothing}
        <td>${!editing ? html`<button class="ghost"
          @click=${() => openFundUnitCard(snap, u, cats.get(u.category_id), unitOf.get(u.linked_unit_id), indicator)}>${u.label}</button>`
          : !u.retired ? html`<button class="ghost" data-fund-edit=${u.id}
          @click=${() => openFundUnitForm(u, snap, rerender)}>${u.label}</button>` : html`<b>${u.label}</b>`} ${fundId(u.id)} ${fundMark(marks[u.id], since)}
          <small class="fund-details">${[
            u.area != null && u.area + ' м²', u.bedrooms != null && 'Спален · ' + u.bedrooms,
            u.capacity != null && 'Мест · ' + u.capacity, u.linked_unit_id != null && 'Дверь ↔ ' + unitOf.get(u.linked_unit_id)?.label,
          ].filter(Boolean).join(' · ')}</small></td>
        <td>${cats.get(u.category_id)?.title || '—'}</td>
        <td title=${fundGroupTitle(snap, u.group_id)}>${fundGroupTitle(snap, u.group_id)}</td><td>${u.floor || ''}</td>
        <td>${(u.flags || []).map(id => indicator(id, false))}</td>
        <td>${fundEscort(snap, u) ? 'Да' : 'Нет'}</td><td class="num fund-acts">${editing && !u.retired ? html`
          <button class="btn btn-sm btn-ghost" data-fund-relabel=${u.id} @click=${() => fundRelabelForm(u, snap.version, rerender)}>Сменить номер</button>
          <button class="btn btn-sm btn-ghost" data-fund-split=${u.id} @click=${() => openFundSplitForm(u, snap, rerender)}>Разделить</button>
          <button class="btn btn-sm btn-ghost" data-fund-retire=${u.id} @click=${() => retire(u)}>Вывести</button>` : nothing}</td>
      </tr>`)}`) : html`<tr><td colspan=${editing ? 8 : 7} class="empty">Объектов в узле нет</td></tr>`}</tbody></table></div></div>`;
}

function fundFlagsTab(data, editing, rerender) {
  const { snap } = data;
  const units = fundScopeUnits(data, false);
  const flags = snap.flags.filter(f => !f.archived);
  if (!flags.length) return html`<div class="empty">Флагов нет — добавьте их в справочнике</div>`;
  /* флаг: одна галочка или все объекты узла; при отказе сервера галочка возвращается */
  const setFlag = async (cb, flagId, unitIds) => {
    const value = cb.checked;
    try { await fundWrite(snap.version, 'PUT', '/api/stays/fund/draft/flags', { flag_id: flagId, unit_ids: unitIds, value }); rerender(); }
    catch (e) { cb.checked = !value; fundFail(e); }
  };
  return html`<p class="hint">${editing ? '«Все в узле» отмечает флаг у всех объектов выбранного узла.' : 'Только просмотр — менять флаги можно в черновике.'}</p>
    <div class="table-wrap" tabindex="0" style="max-height:520px"><table class="data">
      <thead><tr><th>Объект</th>${flags.map(f => html`<th>${fundSwatch(f)} ${f.title}${editing
        ? html`<br><label class="chk"><input type="checkbox" data-fund-flag-all=${f.id} .checked=${!!units.length && units.every(u => u.flags.includes(f.id))}
          @change=${e => setFlag(e.target, f.id, units.map(u => u.id))}> все в узле</label>` : nothing}</th>`)}</tr></thead>
      <tbody>${units.length ? units.map(u => html`<tr><td>${editing && !u.retired ? html`<button class="ghost" data-fund-edit=${u.id}
          @click=${() => openFundUnitForm(u, snap, rerender)}>${u.label}</button>` : html`<b>${u.label}</b>`} ${fundId(u.id)}</td>${flags.map(f =>
        html`<td><input type="checkbox" data-fund-flag=${f.id} data-unit=${u.id} .checked=${u.flags.includes(f.id)} ?disabled=${!editing}
          @change=${e => setFlag(e.target, f.id, [u.id])}></td>`)}</tr>`)
        : html`<tr><td colspan=${flags.length + 1} class="empty">Объектов в узле нет</td></tr>`}</tbody></table></div></div>`;
}

function fundKindForm(kind, onSaved) {
  fundForm(kind ? `Вид «${kind.title}»` : 'Новый вид', html`
    ${fieldRow('Название', textInput('fk-title', kind?.title))}
    ${fieldRow('Порядок', textInput('fk-sort', kind?.sort_order ?? 100, 'number'))}
    ${checkField('fk-expanded', 'Раскрывать раздел на шахматке', kind?.expanded)}`,
  async m => {
    const body = { title: $('#fk-title', m).value, sort_order: Number($('#fk-sort', m).value), expanded: $('#fk-expanded', m).checked };
    await api(kind ? `/api/stays/fund/kinds/${kind.id}` : '/api/stays/fund/kinds', { method: kind ? 'PUT' : 'POST', body });
    toast('Вид сохранён');
  }, onSaved);
}

/* ─────────────── формы черновика ─────────────── */
const unitProperties = ['area', 'bedrooms', 'capacity', 'linked_unit_id'];

function fundUnitBody(u) {
  const { label, category_id, group_id, floor, flags } = u;
  return { label, category_id, group_id, floor, flags, ...Object.fromEntries(unitProperties.map(key => [key, u[key]])) };
}

function fundFlagChoices(unit, snapshot) {
  const flags = snapshot.flags.filter(f => !f.archived || unit?.flags.includes(f.id));
  const sections = [...(snapshot.flag_groups || []), { id: null, title: 'Без группы', multiple: true }];
  return sections.map(group => {
    const items = flags.filter(f => (f.group_id ?? null) === group.id);
    if (!items.length && !group.required) return nothing;
    const name = 'fu-group-' + group.id;
    const selected = items.filter(f => unit?.flags.includes(f.id));
    const conflict = !group.multiple && selected.length > 1;
    return html`<fieldset class="fund-choices"><legend>
      ${group.id == null ? nothing : fundSwatch(group)} ${group.symbol} ${group.title}
      ${group.required ? ' · обязательно при публикации' : ''}</legend>
      ${conflict ? html`<span class="sp-warn">Уточните выбор · ${selected.map(f => f.title).join(', ')}</span>` : nothing}
      ${items.map(f => html`<label class="chk"><input type=${group.multiple ? 'checkbox' : 'radio'}
        name=${name} data-fu-flag=${f.id} .checked=${!conflict && selected.includes(f)}>
        ${fundSwatch(f)} ${f.title}${f.archived ? ' (архив)' : ''}</label>`)}
      ${group.multiple ? nothing : html`<label class="chk"><input type="radio" name=${name}
        ?required=${conflict} .checked=${!selected.length}> Не выбрано</label>`}
      ${items.length ? nothing : 'Добавьте варианты в справочнике особенностей.'}
    </fieldset>`;
  });
}

function openFundUnitForm(unit, snapshot, onSaved) {
  const neighbors = snapshot.units.filter(u => u.id !== unit?.id && (u.linked_unit_id == null || u.linked_unit_id === unit?.id));
  const number = (key, min, step = 1) => html`<input id=${'fu-' + key} type="number" min=${min} step=${step}
    .value=${String(unit?.[key] ?? '')}>`;
  const syncLinks = (m, value) => {
    const group = fundNum($('#fu-group', m).value);
    const floor = $('#fu-floor', m).value.trim();
    const link = $('#fu-link', m);

    const eligible = neighbors.filter(u => u.group_id === group && (u.floor || '') === floor);
    const options = [['', 'Без связи'], ...eligible.map(u => [u.id, u.label])];
    if (value != null && !eligible.some(u => u.id === value)) {
      options.push([value, 'Другой этаж или узел — снимите связь']);
    }
    render(fundOptions(options, value), link);
    link.value = value ?? '';
  };
  fundForm(unit ? `Номер ${unit.label}` : 'Новый номер', html`
    <div class="grid-2">
      ${fieldRow('Номер', textInput('fu-label', unit?.label))}
      ${fieldRow('Категория', selectField('fu-cat', fundCatOptions(snapshot), unit?.category_id))}
      ${fieldRow('Узел', selectField('fu-group', fundGroupOptions(snapshot), unit ? unit.group_id ?? '' : fundUI.node ?? ''))}
      ${fieldRow('Этаж', textInput('fu-floor', unit?.floor))}
      ${fieldRow('Площадь, м²', number('area', 0, 'any'))}
      ${fieldRow('Спален', number('bedrooms', 0))}
      ${fieldRow('Вместимость, чел.', number('capacity', 1))}
      ${fieldRow('Смежная дверь', html`<select id="fu-link"></select>`)}
    </div>
    <p class="hint">Площадь, спальни и вместимость можно не указывать. Дверь связывает два объекта одного узла и этажа.</p>
    ${fundFlagChoices(unit, snapshot)}`,
  async m => {
    if ($('.fund-choices input:invalid', m)) throw new Error('Уточните выбор в группе с несколькими сохранёнными вариантами.');
    const body = { label: $('#fu-label', m).value, category_id: Number($('#fu-cat', m).value),
      group_id: fundNum($('#fu-group', m).value), floor: $('#fu-floor', m).value,
      flags: $$('[data-fu-flag]', m).filter(cb => cb.checked).map(cb => Number(cb.dataset.fuFlag)) };
    for (const key of unitProperties) {
      const field = $(key === 'linked_unit_id' ? '#fu-link' : '#fu-' + key, m);
      if (!field.reportValidity() || (key === 'area' && field.valueAsNumber === 0)) {
        throw new Error('Укажите положительную площадь и вместимость, число спален от нуля или оставьте поля пустыми.');
      }
      const value = fundNum(field.value);
      if (value != null || unit?.[key] != null) body[key] = value;
    }
    if (body.linked_unit_id != null && !neighbors.some(u => u.id === body.linked_unit_id &&
      u.group_id === body.group_id && (u.floor || '') === body.floor.trim())) {
      throw new Error('Сначала снимите связь с объектом другого этажа или узла.');
    }
    await fundWrite(snapshot.version, unit ? 'PUT' : 'POST', unit ? `/api/stays/fund/draft/units/${unit.id}` : '/api/stays/fund/draft/units', body);
    toast('Объект сохранён');
  }, onSaved, m => {
    const link = $('#fu-link', m);
    syncLinks(m, unit?.linked_unit_id);
    $('#fu-group', m).onchange = $('#fu-floor', m).oninput = () => syncLinks(m, fundNum(link.value));
  });
}

function fundRelabelForm(unit, draft, onSaved) {
  fundForm(`Сменить номер ${unit.label}`, fieldRow('Новое обозначение', textInput('fu-label', unit.label)), async m => {
    await fundWrite(draft, 'PUT', `/api/stays/fund/draft/units/${unit.id}`, { ...fundUnitBody(unit), label: $('#fu-label', m).value });
    toast('Номер изменён');
  }, onSaved);
}

function fundMoveForm(units, snapshot, onSaved) {
  if (!units.length) { toast('Отметьте хотя бы один объект', 'err'); return; }
  // Каждый PUT фиксируется отдельно. При повторе учитываем только подтверждённые записи.
  const draft = { ...snapshot.version };
  const moved = new Map();
  fundForm(`Сменить узел: ${units.length} объект.`, fieldRow('Новый узел', selectField('fu-group', fundGroupOptions(snapshot), fundUI.node ?? '')), async m => {
    const gid = fundNum($('#fu-group', m).value);
    if (units.some(u => u.group_id !== gid && u.linked_unit_id != null)) {
      throw new Error('Перед переносом снимите связь в карточке смежного объекта.');
    }
    const button = $('[data-save]', m);
    button.disabled = true;
    try {
      for (const u of units) {
        if (moved.get(u.id) === gid) continue;
        const result = await fundWrite(draft, 'PUT', `/api/stays/fund/draft/units/${u.id}`, { ...fundUnitBody(u), group_id: gid });
        draft.rev = result.rev;
        moved.set(u.id, gid);
      }
    } catch (e) {
      if (moved.size && !staleDraft(e)) {
        toast(`Перенесено в выбранный узел: ${[...moved.values()].filter(id => id === gid).length} из ${units.length}`, 'warn');
        onSaved();
      }
      throw e;
    } finally {
      button.disabled = false;
    }
    fundUI.picked.clear();
    toast('Узел изменён');
  }, onSaved);
}

/* деление: N новых объектов; по умолчанию категория, узел и этаж исходного (флаги сервер наследует) */
function openFundSplitForm(unit, snapshot, onSaved) {
  const parts = [1, 2].map(n => ({ label: `${unit.label}-${n}`, category_id: unit.category_id, group_id: unit.group_id, floor: unit.floor || '' }));
  const draw = m => {
    const set = (i, key, cast = v => v) => e => { parts[i][key] = cast(e.target.value); };
    render(html`${parts.map((p, i) => html`<div class="fund-part">
      <div class="fund-part-head">Часть ${i + 1}${parts.length > 2
        ? html` <button class="btn btn-sm btn-ghost" data-sp-del=${i} @click=${() => { parts.splice(i, 1); draw(m); }}>×</button>` : nothing}</div>
      ${fieldRow('Обозначение', html`<input data-sp-label=${i} .value=${p.label} @input=${set(i, 'label')} @change=${set(i, 'label')}>`)}
      ${fieldRow('Этаж', html`<input data-sp-floor=${i} .value=${p.floor} @input=${set(i, 'floor')} @change=${set(i, 'floor')}>`)}
      ${fieldRow('Категория', html`<select id=${`sp-cat-${i}`} data-sp-cat=${i} @change=${set(i, 'category_id', Number)}>${fundOptions(fundCatOptions(snapshot), p.category_id)}</select>`)}
      ${fieldRow('Узел', html`<select id=${`sp-group-${i}`} data-sp-group=${i} @change=${set(i, 'group_id', fundNum)}>${fundOptions(fundGroupOptions(snapshot), p.group_id ?? '')}</select>`)}
    </div>`)}`, mount($('#sp-parts', m)));
  };
  fundForm(`Разделить ${unit.label}`, html`<p class="hint">Объект выводится из фонда с даты черновика, вместо него — новые.</p>
    <div id="sp-parts"></div><button class="btn btn-sm btn-ghost" id="sp-add">+ Часть</button>`,
  async () => {
    const r = await fundWrite(snapshot.version, 'POST', `/api/stays/fund/draft/units/${unit.id}/split`, { parts });
    toast(`Разделено на ${r.ids.length}`);
  }, onSaved, m => {
    draw(m);
    $('#sp-add', m).onclick = () => { parts.push({ ...parts[parts.length - 1], label: `${unit.label}-${parts.length + 1}` }); draw(m); };
  });
}

/* объединение: у выбранных разные узел или категория — пользователь выбирает сам */
function openFundMergeForm(unitIds, snapshot, onSaved) {
  const units = unitIds.map(id => snapshot.units.find(u => u.id === id)).filter(Boolean);
  if (units.length < 2) { toast('Отметьте хотя бы два объекта', 'err'); return; }
  const same = key => units.every(u => u[key] === units[0][key]);
  const ask = [!same('category_id') && 'категория', !same('group_id') && 'узел', !same('floor') && 'этаж'].filter(Boolean);
  fundForm(`Объединить ${units.map(u => u.label).join(' + ')}`, html`
    ${ask.length ? html`<div class="dict-banner gold"><span>⚠</span><span>У выбранных разные: ${ask.join(', ')} — выберите для нового объекта</span></div>` : nothing}
    <div class="grid-2">
      ${fieldRow('Обозначение', textInput('fm-label', units.map(u => u.label).join('')))}
      ${fieldRow('Категория', selectField('fm-cat', fundCatOptions(snapshot), units[0].category_id))}
      ${fieldRow('Узел', selectField('fm-group', fundGroupOptions(snapshot), units[0].group_id ?? ''))}
      ${fieldRow('Этаж', textInput('fm-floor', units[0].floor))}
    </div>`,
  async m => {
    await fundWrite(snapshot.version, 'POST', '/api/stays/fund/draft/units/merge', { unit_ids: units.map(u => u.id), label: $('#fm-label', m).value,
      category_id: Number($('#fm-cat', m).value), group_id: fundNum($('#fm-group', m).value), floor: $('#fm-floor', m).value });
    fundUI.picked.clear();
    toast('Объекты объединены');
  }, onSaved);
}

function openFundGroupForm(group, snapshot, onSaved, parentId = fundUI.node) {
  const parent = group ? group.parent_id : parentId;
  fundForm(group ? `Узел «${group.title}»` : 'Новый узел', html`
    ${fieldRow('Название', textInput('fg-title', group?.title))}
    ${fieldRow('Родитель', selectField('fg-parent', fundGroupOptions(snapshot, group?.id ?? null).map(([v, t]) => [v, v === '' ? '— корень дерева' : t]), parent ?? ''))}
    ${fieldRow('Порядок', textInput('fg-sort', group?.sort_order ?? 100, 'number'))}
    ${checkField('fg-escorted', 'С сопровождением батлером (и вся ветка узла)', group?.escorted)}`,
  async m => {
    const body = { title: $('#fg-title', m).value, parent_id: fundNum($('#fg-parent', m).value), sort_order: Number($('#fg-sort', m).value),
      escorted: $('#fg-escorted', m).checked };
    await fundWrite(snapshot.version, group ? 'PUT' : 'POST', group ? `/api/stays/fund/draft/groups/${group.id}` : '/api/stays/fund/draft/groups', body);
    toast('Узел сохранён');
  }, onSaved);
}

/* виды для формы категории: архивный — только тот, что уже стоит у этой категории */
function fundKindOptions(snapshot, cat) {
  const kinds = snapshot.kinds.filter(k => !k.archived || k.id === cat?.kind_id);
  return [...(cat ? [] : [['', '— выберите вид']]), ...kinds.map(k => [k.id, k.archived ? `${k.title} (архив)` : k.title])];
}

function fundCategoryForm(cat, data, onSaved) {
  const noKinds = !data.snap.kinds.some(k => !k.archived || k.id === cat?.kind_id);
  fundForm(cat ? `Категория ${cat.code}` : 'Новая категория', html`
    <div class="grid-2">
      ${fieldRow('Код', textInput('fc-code', cat?.code))}
      ${fieldRow('Название', textInput('fc-title', cat?.title))}
      ${fieldRow('Вид', selectField('fc-kind', fundKindOptions(data.snap, cat), cat?.kind_id ?? ''))}
      ${fieldRow('Вес нагрузки', textInput('fc-weight', cat?.weight ?? 1, 'number'))}
      ${fieldRow('Порядок', textInput('fc-sort', cat?.sort_order ?? 100, 'number'))}
    </div>
    ${noKinds ? html`<p class="hint">Сначала заведите вид на вкладке «Виды».</p>` : nothing}
    ${checkField('fc-escorted', 'С сопровождением батлером', cat?.escorted)}`,
  async m => {
    const body = { code: $('#fc-code', m).value, title: $('#fc-title', m).value, kind_id: fundNum($('#fc-kind', m).value),
      weight: Number($('#fc-weight', m).value), sort_order: Number($('#fc-sort', m).value), escorted: $('#fc-escorted', m).checked };
    await fundWrite(data.snap.version, cat ? 'PUT' : 'POST', cat ? `/api/stays/fund/draft/categories/${cat.id}` : '/api/stays/fund/draft/categories', body);
    toast('Категория сохранена');
  }, onSaved);
}

/* ─────────────── предпросмотр и публикация (§4.3–§4.4) ─────────────── */
function fundPropagationLines(result) {
  const name = x => `${FUND_ENTITY[x.entity] || x.entity} ${x.name ?? '#' + x.id}${x.field ? ` (${x.field})` : ''}`;
  const at = x => `в версии с ${dateRu(x.valid_from)}`;
  return [
    ...result.propagated.map(x => html`<li>${at(x)}: ${name(x)} — перенесено</li>`),
    ...result.kept.map(x => html`<li>${at(x)}: ${name(x)} — оставлено её значение${x.reason ? ` (${x.reason})` : ''}</li>`),
    ...result.skipped.map(x => html`<li class="sp-warn">${at(x)}: ${name(x)} — не перенесено: ${x.reason}</li>`),
  ];
}

function openFundPublish({ versions, draftSnap }, onDone) {
  const draft = draftSnap.version;
  const later = versions.filter(v => v.status === 'published' && v.valid_from > draft.valid_from);
  /* брони без объекта и в категории без объектов — кандидаты на перевод; список копится
     между проверками: переведённая бронь из предупреждений уходит, но галочка остаётся */
  const candidates = new Map();
  const picks = {};
  const body = m => ({ propagate: later.length ? $('#fp-propagate', m).checked : true,
    transfers: Object.entries(picks).filter(([, p]) => p.on).map(([rid, p]) => ({ reservation_id: Number(rid), category_id: p.category_id })) });
  const draw = (m, r) => {
    const res = r.result;
    res.affected.unassigned.concat(res.affected.category_missing)
      .filter(w => w.reservation_id != null).forEach(w => { if (!candidates.has(w.reservation_id)) candidates.set(w.reservation_id, w.text); });
    const lines = fundDiffLines(res.fund_diff, draftSnap);
    const prop = fundPropagationLines(res);
    const opts = fundCatOptions(draftSnap);
    render(html`
      <div class="sp-head">Фонд с ${dateRu(draft.valid_from)}</div>
      ${lines.length ? html`<ul>${lines.map(l => html`<li>${l}</li>`)}</ul>` : html`<div class="muted">Фонд не меняется</div>`}
      ${prop.length ? html`<div class="sp-head">Поздние версии</div><ul>${prop}</ul>` : nothing}
      <div id="fp-alloc"></div>
      ${candidates.size ? html`<div class="sp-head">Перевести брони без объекта на категорию</div>${[...candidates].map(([rid, t]) => {
        const p = picks[rid] || (picks[rid] = { on: false, category_id: opts[0]?.[0] });
        return html`<div class="sb-line"><label class="chk"><input type="checkbox" data-fp-transfer=${rid} .checked=${p.on}
            @change=${e => { p.on = e.target.checked; }}> ${t}</label>
          → <select id=${`fp-cat-${rid}`} data-fp-transfer-cat=${rid} @change=${e => { p.category_id = Number(e.target.value); }}>${fundOptions(opts, p.category_id)}</select></div>`;
      })}<p class="hint">Перевод входит в публикацию; «Проверить» покажет размещение с переводом.</p>` : nothing}`, mount($('#fp-out', m)));
    renderPreview(r.diff, $('#fp-alloc', m), r.overbook_refused);
  };
  const report = (m, e) => {
    render(html`<div class="sp-warn" role="alert">${e.message}</div>`, mount($('#fp-out', m)));
    if (staleDraft(e)) {
      $('#fp-check', m).disabled = true;
      $('#fp-publish', m).disabled = true;
    }
    fundFail(e);
  };
  const check = async m => {
    try { draw(m, await fundWrite(draft, 'POST', '/api/stays/fund/draft/publish?preview=1', body(m))); }
    catch (e) { report(m, e); }
  };
  openModal({
    title: `Публикация фонда с ${dateRu(draft.valid_from)}`, wide: true,
    body: html`${later.length ? html`<label class="chk"><input id="fp-propagate" type="checkbox" checked
        @change=${e => check(e.target.closest('.modal'))}> Применить к поздним версиям (с ${later.map(v => dateRu(v.valid_from)).join(', ')})</label>` : nothing}
      <div id="fp-out" class="sp-out"><div class="muted">Проверяем…</div></div>`,
    footer: html`<button class="btn btn-ghost" data-close @click=${closeModal}>Отмена</button><button class="btn" id="fp-check">Проверить</button>
      <button class="btn btn-primary" id="fp-publish">Опубликовать</button>`,
    onMount(m) {
      $('#fp-check', m).onclick = () => check(m);
      $('#fp-publish', m).onclick = async () => {
        try {
          const r = await fundWrite(draft, 'POST', '/api/stays/fund/draft/publish', body(m));
          closeModal();
          const moved = r.result.transfers.length;
          toast(`Фонд опубликован с ${dateRu(r.result.version.valid_from)}${moved ? ` · переведено броней: ${moved}` : ''}`);
          fundUI.view = r.result.version.id;
          onDone();
        } catch (e) { report(m, e); }
      };
      check(m);
    },
  });
}

/* Удаление будущей опубликованной версии перераспределяет брони — как публикация: сначала
   предпросмотр (что изменится), «Удалить» недоступно, пока появляется овербукинг без права
   «Овербукинг» (сервер ответит 409 с тем же текстом) */
function openFundVersionDelete(v, onDone) {
  const url = `/api/stays/fund/versions/${v.id}?published=1`;
  const out = m => mount($('#fvd-out', m));
  openModal({
    title: `Удалить версию фонда с ${dateRu(v.valid_from)}`, wide: true,
    body: html`<p class="hint">Брони с этой даты распределятся по фонду предыдущей версии.</p><div id="fvd-out" class="sp-out"><div class="muted">Проверяем…</div></div>`,
    footer: html`<button class="btn btn-ghost" data-close>Отмена</button>
      <button class="btn" id="rf-preview">Проверить</button><button class="btn btn-primary" data-save>Удалить</button>`,
    onMount(m) {
      const flow = {
        async preview() {
          const check = $('#rf-preview', m);
          check.disabled = true;
          $('[data-save]', m).disabled = true;
          try {
            const r = await api(`${url}&preview=1`, { method: 'DELETE' });
            renderPreview(r.diff, out(m), r.overbook_refused);
            return r;
          } finally {
            check.disabled = false;
          }
        },
        save: () => api(url, { method: 'DELETE' }),
      };
      staysBindGatedFoot(m, flow, { okText: 'Версия удалена', out: () => out(m),
        onSaved: () => { fundUI.view = null; onDone(); } });
      $('#rf-preview', m).click();
    },
  });
}

/* ─────────────── файл фонда (§9) ─────────────── */
/* multipart-запрос: api() шлёт только JSON. Ошибки файла — 422 {errors: [{sheet, row, message}]} */
function openFundFlagsDict() {
  openFundFeatures(fundUI.data.snap, async () => {
    await renderStaysFund(fundUI.host);
    openFundFlagsDict();
  });
}
