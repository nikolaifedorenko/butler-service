/* ══════════════════════════════════════════════════════════════════════
   РАЗДЕЛ «НАСТРОЙКИ» — область с под-разделами.

   Реализация целевой информационной архитектуры (docs/archive/PROPOSAL-SETTINGS-IA-2026-10-19.md):
   единый центр конфигурации объекта. Под-навигация по группам («Расчёт»,
   «Персонал и смены», «Объект», «Доставка», «Администрирование»), hash-адрес
   каждого экрана (#/settings/pay), поиск по настройкам, экран «Обзор» со здоровьем
   конфигурации, формы вместо JSON и черновик версии справочников с diff.
   В группу «Объект» переехали справочники из операционных разделов: ночной
   обход (зоны/объекты/чек-листы/службы — право night.edit) и электрокары
   (парк/места стоянки — право cars.manage); «Права доступа» и «Журнал аудита»
   убраны из верхнего меню и открываются из группы «Администрирование».

   Порядок экранов — по частоте обращений и цене ошибки, а не по порядку таблиц БД.
   Правила оплаты (то, что определяет деньги) — первый класс: карточки модификаторов,
   переопределения, мастер «что → кому → когда» и «Проверитель», который объясняет
   значение для (сотрудник, день) тем же доменным приоритетом 1–7, что и расчёт.

   Модуль на lit-html (ADR-0013, раздел 7). Помощники экранов — в двух видах: шаблоны (…View)
   для переведённых экранов и строки (settingsHead, settingsPanel…) для ещё не переведённых;
   строковые уйдут, когда переедет последний экран (шаг 6з).

   Экраны — по файлу на экран: modules/settings_<экран>.js;
   здесь — оболочка, реестр, состояние, черновик и публикация версии, здоровье, поиск.
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

import { configureLimits, showSessions } from './recovery.js';
import { can, navigate } from '../app.js';
import { MODULE_SCREENS, registerModule } from '../registry.js';
import {
  $, $$, api, authContextIsCurrent, authContextSnapshot, closeModal, confirmDialog, cssColor, dateRu, hours, loadGenerationFor, openModal, plural, state, toast, todayISO,
  withAlpha,
} from '../core.js';
import { html, mount, nothing, render, svg } from '../ui/html.js';
import { fmtGdValue, v4CodeColor } from './timesheet_common.js';

/* ─────────────────────────── реестр под-разделов ─────────────────────────── */
const SETTINGS_ICONS = {
  home: svg`<path d="M4 11l8-7 8 7v9a1 1 0 0 1-1 1h-5v-6H10v6H5a1 1 0 0 1-1-1z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/>`,
  calc: svg`<rect x="5" y="3" width="14" height="18" rx="2" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M8 7h8M8 11h3M13 11h3M8 15h3M13 15h3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  money: svg`<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M12 7v10M9.5 9.5h4a1.6 1.6 0 0 1 0 3.2h-3a1.6 1.6 0 0 0 0 3.2h4" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round"/>`,
  codes: svg`<rect x="3" y="5" width="18" height="15" rx="2" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M3 10h18M8 5v15" stroke="currentColor" stroke-width="1.7"/><path d="M12 14h6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  people: svg`<circle cx="9" cy="8" r="3.1" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M3.5 20c.8-3.3 3-5 5.5-5s4.7 1.7 5.5 5" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round"/><path d="M16 11h5M18.5 8.5v5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  cal: svg`<rect x="3" y="5" width="18" height="16" rx="2" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M3 10h18M8 3v4M16 3v4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="12" cy="15" r="1.4" fill="currentColor"/>`,
  shift: svg`<circle cx="12" cy="12" r="8.6" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M12 7.2V12l3.2 2" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`,
  doc: svg`<path d="M6 3h8l4 4v14H6z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><path d="M9 12h7M9 16h7M9 8h3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  gear: svg`<circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M12 3v2.5M12 18.5V21M4.2 7.5l2.2 1.3M17.6 15.2l2.2 1.3M4.2 16.5l2.2-1.3M17.6 8.8l2.2-1.3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  code: svg`<path d="M9 6l-5 6 5 6M15 6l5 6-5 6" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`,
  shield: svg`<path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><path d="M9.4 12.2l1.9 1.9 3.4-3.6" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`,
  list: svg`<path d="M6 3h9l4 4v14H6z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><path d="M9 11h7M9 15h7M9 7h4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
  mail: svg`<rect x="3" y="5.5" width="18" height="13" rx="2" stroke="currentColor" stroke-width="1.7" fill="none"/><path d="M3.8 7l8.2 6 8.2-6" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/>`,
  moon: svg`<path d="M20 13.5A8.5 8.5 0 0 1 10.5 4 8.5 8.5 0 1 0 20 13.5z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/>`,
  car: svg`<path d="M4 16v-3.2L6.2 8h11.6L20 12.8V16" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><rect x="3" y="15" width="18" height="4.5" rx="1.6" stroke="currentColor" stroke-width="1.7" fill="none"/><circle cx="7.3" cy="17.2" r="1" fill="currentColor"/><circle cx="16.7" cy="17.2" r="1" fill="currentColor"/>`,
};

/* Состав раздела — единый центр конфигурации
   (docs/archive/PROPOSAL-SETTINGS-IA-2026-10-19.md): группы «Расчёт», «Персонал и смены»,
   «Объект» (ночной обход, электрокары, документы), «Доставка», «Администрирование».
   Подписи, группы, порядок и право ВИДИМОСТИ экранов объявляют манифесты модулей (Screen,
   шаг 5.4) — список приходит в /api/auth/me уже по правам; рендер и иконку регистрирует
   файл, где живёт экран (registerModule): справочники «Объекта» — modules/night_dict.js и
   modules/cars_dict.js. `external` — переход в самостоятельный view:
   «Права доступа» и «Журнал аудита» убраны из верхнего меню и открываются
   отсюда. Право правки экраны проверяют сами (night.edit, cars.manage, settings.edit). */
registerModule({ views: { settings: loadSettings } });   // экраны регистрируют свои файлы settings_*.js

/* Экраны в порядке манифестов, с записями групп ({ group }) перед первым экраном группы. */
export function settingsScreens() {
  const out = [];
  let group = null;
  (state.settingsScreens || []).forEach(({ group: g, ...s }) => {
    if (s.id === 'security' && (state.user.role !== 'admin' || state.user.impersonated)) return;
    if (!can(s.perm || 'settings.view')) return;
    if (g && g !== group) out.push({ group: g });
    group = g;
    out.push({ ...s, ...MODULE_SCREENS[s.id] });   // без group: запись с group — заголовок
  });
  return out;
}
function settingsTitle(id) { return settingsScreens().find(s => s.id === id)?.title; }

export { settingsOpen } from '../app.js';

/* Карточки правил: описание и пример для пользователя. */
export const SETTINGS_MODS = [
  { name: 'pays_overtime', title: 'Оплачиваются ли переработки', type: 'bool', def: 'Да',
    what: 'Переработка дня идёт в УТ («Да») или в банк часов по весу кода («Нет»).',
    ex: '12 ч по двойному тарифу дадут 24 ч в банке' },
  { name: 'double_overtime', title: 'Двойные переработки', type: 'bool', def: 'Нет',
    what: 'Вес часа переработки = 2: коды ДЯ2/ДН2 вместо ДЯ/ДН.',
    ex: 'Дни двойной оплаты автоматически получают двойной тариф' },
  { name: 'plan_equals_fact', title: 'План=Факт', type: 'tri', def: 'Нет',
    what: 'День без отметок и без факта считается отработанным как запланировано.',
    ex: 'Если в день командировки нет отметок, засчитаются плановые часы' },
  { name: 'counts_in_ut', title: 'Учитываются ли часы в УТ', type: 'bool', def: 'по коду дня',
    what: 'Переопределяет колонку «Учитывается в УТ» из справочника кодов Табеля.',
    ex: 'Без отдельного правила действует настройка кода дня' },
];
export const SETTINGS_LEVEL_FORMS = { 1: 'сотрудник + день', 2: 'сотрудник + период', 3: 'группа + день',
  4: 'группа + период', 5: 'все + день', 6: 'все + период', 7: 'общее правило' };

/* ─────────────────────────── состояние раздела ─────────────────────────── */
/* Отдельный объект, а не поля глобального `state`: здесь живут черновик версии
   справочников и кеши запросов экрана, которые не нужны остальным разделам. */
const emptySettings = () => ({
  screen: null,
  data: null,          // /api/settings
  health: null,        // /api/engine-settings/health
  engine: null,        // /api/engine-settings
  draft: null,         // черновик payload (копия active.payload)
  calYear: 0, calMonth: 0,
  shiftTab: 'work',
  payFilter: '',
});
export const settingsUI = { ...emptySettings(), searchBound: false };

export function resetSettings() {
  Object.assign(settingsUI, emptySettings());
}

export async function settingsEngine() {
  if (settingsUI.engine) return settingsUI.engine;
  const gen = settingsRenderGen, auth = authContextSnapshot();
  const engine = await api('/api/engine-settings');
  // Запоздалый ответ не должен заменить основу черновика нового экрана.
  if (gen === settingsRenderGen && authContextIsCurrent(auth)) settingsUI.engine = engine;
  return engine;
}
export async function settingsHealth() {
  if (!settingsUI.health) settingsUI.health = await api('/api/engine-settings/health', { silent: true });
  return settingsUI.health;
}
export function settingsPayload() { return settingsUI.engine?.active?.payload || null; }
export function settingsDraft() {
  const p = settingsPayload();
  if (!p) return null;
  if (!settingsUI.draft) settingsUI.draft = JSON.parse(JSON.stringify(p));
  return settingsUI.draft;
}
function settingsDirty() {
  const p = settingsPayload();
  return !!(p && settingsUI.draft && JSON.stringify(p) !== JSON.stringify(settingsUI.draft));
}
export async function settingsRefresh({ clearDraft = false } = {}) {
  settingsUI.health = null;
  // Сохраняем черновик вместе с исходной версией для сравнения и проверки при публикации.
  if (clearDraft || !settingsDirty()) {
    settingsUI.engine = null;
    settingsUI.draft = null;
  }
  await loadSettings();
}

/* ─────────────────────────── мелкие помощники ─────────────────────────── */
export function settingsHm(min) {
  const m = ((Number(min) || 0) % 1440 + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}
export function settingsMin(hhmm) {
  const [h, m] = String(hhmm || '').split(':').map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}
export function settingsSnap(min, step) {
  const s = Number(step) || 15;
  return Math.round((Number(min) || 0) / s) * s;
}
export function settingsHoursText(min) {
  const m = Number(min) || 0;
  return `${hours(m / 60)} ч`;
}
export function settingsCodeColor(code, policy) {
  const from = policy?.[code]?.color;
  return cssColor(from, v4CodeColor(code, null));
}
/* Привязка клика к элементу, которого может не быть: кнопки правки не отрисовываются
   без права settings.edit, и обращение к null роняло весь экран (найдено снимком
   интерфейса под супервайзером). */
function settingsFail(host, e) {
  render(html`<div class="panel"><h3 class="panel-title">Не загрузилось</h3>
    <p style="color:var(--danger);font-weight:600">${e?.message || e}</p>
    <p class="hint">Проверьте соединение и повторите. Если ошибка повторяется — откройте
    «Система → Диагностика» и пришлите текст ошибки.</p>
    <button class="btn btn-sm" id="st-retry" @click=${() => settingsRefresh()}>Повторить</button></div>`, mount(host));
}

/* ── шаблонные помощники экранов (переведённые экраны берут их вместо строковых) ── */
export const settingsPanelView = (title, body, extra, section) => html`<div class="panel">${title
  ? html`<h3 class="panel-title" id=${section || nothing}>${title}</h3>` : nothing}${extra || nothing}${body}</div>`;
export const settingsHeadView = (title, sub, right) => html`<div class="page-head"><div><h2>${title}</h2><div class="sub">${sub}</div></div>
    <div class="spacer"></div>${right || nothing}</div>`;
export const settingsLevelBadgeView = level => html`<span class=${`level-badge${level === 7 ? ' l7' : ''}`} title=${`Уровень приоритета ${level}: ${SETTINGS_LEVEL_FORMS[level] || ''}`}>${level}</span>`;
export const settingsChainView = chain => (!chain || !chain.length ? nothing : html`<div class="chain">${chain.map((c, i) => html`${i ? html`<span class="arrow">→</span>` : nothing}
    <span class=${`step${c.hit ? ' hit' : ''}`}>${settingsLevelBadgeView(c.level)} ${c.form}${c.hit ? ' ✓' : ''}</span>`)}</div>`);
export function settingsCodePillView(code, policy) {
  const c = settingsCodeColor(code, policy);
  return html`<span class="code-pill" style=${`background:${withAlpha(c, .16)};box-shadow:inset 0 0 0 1px ${c};color:var(--text)`}>${code}</span>`;
}

/* ─────────────────────────── оболочка раздела ─────────────────────────── */
function settingsScreenAllowed(id) {
  /* id обязателен: у записей групп ({ group: … }) его нет, и find по undefined
     матчил бы группу — экран «undefined» вместо «Обзора» (найдено сценарием) */
  if (!id) return false;
  const item = settingsScreens().find(s => s.id === id);
  return !!item && !item.external && (!item.perm || can(item.perm));
}

let settingsShellData;

export async function loadSettings() {
  const host = $('#view-settings');
  const fresh = loadGenerationFor(host), auth = authContextSnapshot();
  const current = () => fresh() && authContextIsCurrent(auth) && state.view === 'settings';
  const route = location.hash.match(/^#\/settings\/([a-z_-]+)(?:\/([a-z_-]+))?$/);
  const fromHash = route?.[1];
  const screen = settingsScreenAllowed(fromHash) ? fromHash
    : (!route && settingsScreenAllowed(settingsUI.screen) ? settingsUI.screen : settingsScreens().find(s => s.id)?.id);
  if (!screen) { render(nothing, mount(host)); return; }
  settingsUI.screen = screen;
  if (!settingsUI.calYear) { settingsUI.calYear = state.year; settingsUI.calMonth = state.month; }

  const ready = can('settings.view')
    ? Promise.all([
      api('/api/settings', { silent: true }).catch(() => null),
      api('/api/engine-settings/health', { silent: true }).catch(() => null),
    ]) : Promise.resolve([null, null]);
  settingsShellData = ready.then(([data, health]) => {
    if (!current()) return;
    settingsUI.data = data;
    settingsUI.health = health;
    const errors = (health?.checks || []).filter(c => c.level === 'error').length;
    settingsRenderNav(health, errors);
  });
  render(html`
    <div class="page-head settings-heading">
      <h2>Настройки</h2>
      ${!state.user.impersonated ? html`<button class="btn btn-sm" @click=${showSessions}>Активные сеансы</button>` : nothing}
      ${state.user.role === 'admin' && !state.user.impersonated
        ? html`<button class="btn btn-sm" @click=${configureLimits}>Ограничения доступа</button>` : nothing}
      <button class="settings-search" id="st-search" aria-label="Поиск по настройкам" @click=${() => settingsSearchPalette()}>
        <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><circle cx="11" cy="11" r="6.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M16 16l4.5 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
        <span>Поиск по настройкам…</span></button>
    </div>
    <div class="settings-layout">
      <nav class="settings-nav" id="st-nav" aria-label="Под-разделы настроек"></nav>
      <div class="settings-body" id="st-body"></div>
    </div>`, mount(host));
  settingsRenderNav(null, 0);
  await settingsRenderScreen({ tab: screen === fromHash ? route?.[2] : undefined });
}

export function settingsRenderNav(health = navCache.health, errors = navCache.errors) {
  const nav = $('#st-nav');
  if (!nav) return;
  Object.assign(navCache, { health, errors });
  const s = health?.stats || {};
  const checks = health?.checks || [];
  const counters = {
    overview: errors ? { n: checks.length, bad: true } : null,
    pay: s.rules_active ? { n: s.rules_active } : null,
    codes: s.codes ? { n: s.codes } : null,
    shifts: { n: (state.shiftTypes || []).filter(x => !x.archived).length },
    calendar: s.rules_upcoming ? { n: s.rules_upcoming } : null,
  };
  const screens = settingsScreens();
  const current = screens.find(item => item.id === settingsUI.screen);
  const activeId = current?.navParent || current?.id;
  const allowed = screens.filter(item => !item.navParent);
  /* телефон: вместо ленты из тридцати кнопок — одна кнопка с текущим экраном и список в окне */
  const pick = () => openModal({
    title: 'Раздел настроек',
    body: html`<div class="st-pick-list">${allowed.map(item => (item.group
      ? html`<div class="nav-group">${item.group}</div>`
      : html`<button class=${`st-pick-item${item.id === activeId ? ' active' : ''}`} data-st-pick=${item.id}
        @click=${() => { closeModal(); settingsGo(item.id); }}>${item.title}${item.external ? ' ↗' : ''}</button>`))}</div>`,
  });
  render(html`<button class="settings-nav-pick" id="st-pick" @click=${pick}>
      <span class="muted">Раздел</span><b>${settingsTitle(settingsUI.screen) || 'Обзор'}</b><span class="chev" aria-hidden="true">▾</span></button>
    ${allowed.map(item => {
    if (item.group) return html`<div class="nav-group">${item.group}</div>`;
    const c = counters[item.id];
    return html`<button class=${`nav-item${item.id === activeId ? ' active' : ''}`} data-st=${item.id} title=${item.title}
      aria-current=${item.id === activeId ? (current?.navParent ? 'location' : 'page') : nothing}
      @click=${() => settingsGo(item.id)}>
      <svg viewBox="0 0 24 24" aria-hidden="true">${SETTINGS_ICONS[item.icon] || nothing}</svg>
      <span>${item.title}${item.external ? ' ↗' : ''}</span>
      ${c ? html`<span class=${`cnt${c.bad ? ' bad' : ''}`}>${c.n}</span>` : nothing}</button>`;
  })}<div class="nav-foot">${health?.version?.valid_from
    ? `Настройки действуют с ${dateRu(health.version.valid_from)}` : 'Справочники по умолчанию'}<br>${errors
    ? html`<b style="color:var(--danger)">ошибок в настройках: ${errors}</b>`
    : 'замечаний к настройкам нет'}</div>`, nav);
}
const navCache = { health: null, errors: 0 };

export function settingsGo(id, { tab, section, focus = false } = {}) {
  // settingsScreens заново проверяет права манифеста, включая отозванные после отрисовки меню.
  const item = settingsScreens().find(s => s.id === id);
  if (!item) return;
  if (item.external) { navigate(item.external); return; }
  const show = () => {
    if (id === settingsUI.screen && !tab && section && focusSettingsSection($('#st-body'), section)) return;
    settingsUI.screen = id;
    settingsRenderScreen({ tab, section, focus });
  };
  const previous = settingsScreens().find(s => s.id === settingsUI.screen);
  if (id !== settingsUI.screen && !item.preservesDraft && !previous?.preservesDraft && settingsDirty()) {
    confirmDialog('Черновик не опубликован',
      'В справочниках есть несохранённые изменения. Перейти на другой экран и потерять черновик?',
      () => { settingsUI.draft = null; show(); },
      'Потерять и перейти');
    return;
  }
  show();
}

/* Поколение рендера экрана настроек: при быстром
   переключении экранов медленный render прежнего экрана возвращался ПОСЛЕ
   нового и перезаписывал #st-body чужим содержимым (nav подсвечивал один
   экран, показывался другой). */
/* Последний закрытый период — по сотрудникам: закрытие
   «всё или ничего», но период мог остаться закрытым частично (прежние правила, сбой);
   тогда — сколько закрыто и у кого нет, чтобы докрыть «Закрыть месяц». */
export function closedPeriodText(lc, { recalcNote = true } = {}) {
  if (!lc) return 'закрытых периодов нет';
  const head = `начинается ${dateRu(lc.start)}`;
  if (lc.complete) {
    return `${head} — закрыт у всех (${lc.total})`
      + (recalcNote && lc.recalc_available ? ' · доступен пересчёт' : '');
  }
  const names = (lc.not_closed || []).slice(0, 5).join(', ');
  const more = (lc.not_closed || []).length > 5 ? ` и ещё ${lc.not_closed.length - 5}` : '';
  return `${head} — закрыт у ${lc.closed_count} из ${lc.total} · не закрыт: ${names}${more}`;
}

let settingsRenderGen = 0;

function focusSettingsSection(host, section) {
  return focusSettingsTarget(host?.querySelector(`#${CSS.escape(section)}`));
}

function focusSettingsTarget(target) {
  if (!target) return false;
  if (target.tabIndex < 0) target.tabIndex = -1;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: 'start' });
  return true;
}

export async function settingsRenderScreen({ tab, section, focus = false } = {}) {
  const gen = ++settingsRenderGen;
  const old = $('#st-body');
  if (!old) return;
  /* Рендерим в СВЕЖИЙ узел: запоздалый render предыдущего экрана пишет в уже
     отсоединённый старый узел и невидим; id/class сохраняются (cloneNode),
     поэтому $('#st-body') везде указывает на актуальный узел. */
  const body = old.cloneNode(false);
  old.replaceWith(body);
  /* fallback — «Обзор», а не settingsScreens()[1]: после перегруппировки
     под этим индексом может оказаться запись группы без render */
  const item = settingsScreens().find(s => s.id && s.id === settingsUI.screen)
    || settingsScreens().find(s => s.id);
  if (!item) return;
  settingsUI.screen = item.id;
  history.replaceState(null, '', `#/settings/${item.id}`);
  settingsRenderNav();
  render(html`<div class="skel-wrap"><div class="skel-line skel-lg"></div><div class="skel-line"></div><div class="skel-line"></div></div>`, mount(body));
  body.scrollTop = 0;
  const visible = () => body.isConnected && state.view === 'settings';
  try {
    if (!item.preservesDraft) await settingsShellData;
    if (gen !== settingsRenderGen || !visible()) return;
    await item.render(body, tab);
  } catch (e) {
    if (gen === settingsRenderGen && visible()) {
      console.error('экран настроек', item.id, e);
      settingsFail(body, e);
    }
  }
  if (gen !== settingsRenderGen || !visible()) return;
  settingsUpdateDraftBars();
  if (section && focusSettingsSection(body, section)) return;
  if (focus) focusSettingsTarget((tab && body.querySelector('[aria-pressed="true"]')) || body.querySelector('h2'));
}

/* Черновик версии справочников: одна плавающая панель на всех экранах, где он есть. */
export function settingsUpdateDraftBars() {
  const dirty = settingsDirty();
  const n = dirty ? settingsDiff(settingsPayload(), settingsUI.draft).length : 0;
  $$('[data-draft-bar]').forEach(bar => {
    bar.classList.toggle('idle', !dirty);
    const t = $('.t', bar);
    t.textContent = n ? `Не опубликовано ${n} ${plural(n, 'изменение', 'изменения', 'изменений')}`
      : (dirty ? 'Есть неопубликованные изменения' : '');
    $$('[data-draft-act]', bar).forEach(b => { b.disabled = !dirty; });
  });
}
const draftDiff = () => settingsDiffModal(settingsPayload(), settingsUI.draft, 'Черновик против действующей версии');
const draftReset = () => confirmDialog('Сбросить черновик?',
  'Несохранённые изменения справочников будут потеряны.',
  () => { settingsUI.draft = null; settingsRenderScreen(); }, 'Сбросить', false);
/* то же шаблоном: обработчики привязаны к кнопкам сразу */
export function settingsDraftBarView() {
  if (!can('settings.edit')) return nothing;
  return html`<div class="draft-bar idle" data-draft-bar>
    <span class="t" role="status"></span>
    <span class="spacer"></span>
    <button class="btn btn-sm" data-draft-diff data-draft-act disabled @click=${draftDiff}>Что изменилось</button>
    <button class="btn btn-sm" data-draft-reset data-draft-act disabled @click=${draftReset}>Сбросить</button>
    <button class="btn btn-sm btn-primary" data-draft-publish data-draft-act disabled @click=${() => settingsPublishModal()}>Опубликовать с даты…</button>
  </div>`;
}

/* ─────────────────────────── diff и публикация версии ─────────────────────────── */
function settingsGranularityText(g) { return g === 'half_month' ? 'полмесяца (1–15 / 16–конец)' : 'месяц'; }

function settingsDiff(base, draft) {
  const out = [];
  if (!base || !draft) return out;
  const push = (block, text) => out.push({ block, text });
  const scalar = (key, label, fmt) => {
    const a = base[key], b = draft[key];
    if (String(a) !== String(b)) push('Каркас', `${label}: ${fmt ? fmt(a) : a} → ${fmt ? fmt(b) : b}`);
  };
  scalar('tz', 'Часовой пояс');
  scalar('period_granularity', 'Период расчёта', settingsGranularityText);
  scalar('step_minutes', 'Шаг расчёта', v => `${v} мин`);
  scalar('late_limit_minutes', 'Лимит опоздания', v => `${v} мин`);
  scalar('day_limit_minutes', 'Лимит часов в дне', v => `${v} мин`);

  const cat = (p, code) => (p.categories || []).find(c => c.code === code) || null;
  const day = cat(base, 'ДЯ'), dayNew = cat(draft, 'ДЯ');
  if (day && dayNew && (day.start_minute !== dayNew.start_minute || day.end_minute !== dayNew.end_minute)) {
    push('Категории времени', `Дневные часы (ДЯ): ${settingsHm(day.start_minute)}–${settingsHm(day.end_minute)} → `
      + `${settingsHm(dayNew.start_minute)}–${settingsHm(dayNew.end_minute)} (ночные ДН — дополнение суток)`);
  }
  Object.keys({ ...(base.weights || {}), ...(draft.weights || {}) }).forEach(k => {
    const a = base.weights?.[k], b = draft.weights?.[k];
    if (String(a) !== String(b)) push('Веса кодов УТ', `${k}: ${a ?? '—'} → ${b ?? '—'}`);
  });
  ['cascade_order', 'placement_order'].forEach(key => {
    const a = (base[key] || []).join(' → '), b = (draft[key] || []).join(' → ');
    if (a !== b) push(key === 'cascade_order' ? 'Порядок каскада' : 'Порядок размещения', `${a || '—'} → ${b || '—'}`);
  });
  const gA = base.groups || [], gB = draft.groups || [];
  gB.filter(g => !gA.includes(g)).forEach(g => push('Группы', `добавлена «${g}»`));
  gA.filter(g => !gB.includes(g)).forEach(g => push('Группы', `исключена «${g}»`));

  const codesA = base.day_code_policy || {}, codesB = draft.day_code_policy || {};
  Object.keys(codesB).filter(c => !codesA[c]).forEach(c =>
    push('Коды Табеля', `добавлен «${c}»${codesB[c].title ? ` — ${codesB[c].title}` : ''}`));
  Object.keys(codesA).filter(c => !codesB[c]).forEach(c => push('Коды Табеля', `исключён «${c}»`));
  Object.keys(codesA).filter(c => codesB[c]).forEach(c => {
    const a = codesA[c], b = codesB[c];
    ['carries_hours', 'accepts_ut', 'counts_in_ut', 'plan_equals_fact_auto'].forEach(f => {
      if (!!a[f] !== !!b[f]) {
        const labels = { carries_hours: 'несёт часы', accepts_ut: 'принимает коды УТ',
          counts_in_ut: 'учитывается в УТ', plan_equals_fact_auto: '«План=Факт» = Авто' };
        push('Коды Табеля', `«${c}» · ${labels[f]}: ${a[f] ? 'Да' : 'Нет'} → ${b[f] ? 'Да' : 'Нет'}`);
      }
    });
    for (const [key, label] of [['punch_in', 'отметка прихода'], ['punch_out', 'отметка ухода']]) {
      const before = a[key] !== false, after = b[key] !== false;
      if (before !== after) push('Коды Табеля', `«${c}» · ${label}: ${before ? 'Да' : 'Нет'} → ${after ? 'Да' : 'Нет'}`);
    }
    if ((a.doc_type || '') !== (b.doc_type || '')) {
      push('Коды Табеля', `«${c}» · заявление: ${a.doc_type || '—'} → ${b.doc_type || '—'}`);
    }
    if ((a.title || '') !== (b.title || '')) push('Коды Табеля', `«${c}» · название: ${a.title || '—'} → ${b.title || '—'}`);
    if ((a.color || '') !== (b.color || '')) push('Коды Табеля', `«${c}» · цвет: ${a.color || '—'} → ${b.color || '—'}`);
  });
  const wA = base.windows || {}, wB = draft.windows || {};
  Object.keys(wB).filter(k => !wA[k]).forEach(k =>
    push('Окна и значения', `добавлено «${k}»: ${settingsHm(wB[k].start_minute)}–${settingsHm(wB[k].end_minute)}`));
  Object.keys(wA).filter(k => !wB[k]).forEach(k => push('Окна и значения', `удалено «${k}»`));
  Object.keys(wA).filter(k => wB[k]).forEach(k => {
    if (wA[k].start_minute !== wB[k].start_minute || wA[k].end_minute !== wB[k].end_minute) {
      push('Окна и значения', `«${k}»: ${settingsHm(wA[k].start_minute)}–${settingsHm(wA[k].end_minute)} → `
        + `${settingsHm(wB[k].start_minute)}–${settingsHm(wB[k].end_minute)}`);
    }
  });
  const gdA = base.global_defaults || {}, gdB = draft.global_defaults || {};
  SETTINGS_MODS.filter(m => m.name in gdB || m.name in gdA).forEach(m => {
    const a = gdA[m.name], b = gdB[m.name];
    if (String(a) !== String(b)) {
      push('Правила оплаты', `${m.title} (глобально): ${fmtGdValue(m.name, a)} → ${fmtGdValue(m.name, b)}`);
    }
  });
  return out;
}

export function settingsDiffModal(base, draft, title) {
  const lines = settingsDiff(base, draft);
  openModal({
    title: title || 'Что изменилось', wide: true,
    subtitle: lines.length ? `${lines.length} ${plural(lines.length, 'правка', 'правки', 'правок')} в черновике` : 'изменений нет',
    body: lines.length
      ? html`<div class="settings-list">${[...new Set(lines.map(l => l.block))].map(block => html`
          <div class="panel" style="margin:0;box-shadow:none">
            <h3 class="panel-title">${block}</h3>
            ${lines.filter(l => l.block === block).map(l =>
              html`<div class="kv"><span class="v" style="text-align:left;font-weight:600">${l.text}</span></div>`)}
          </div>`)}</div>`
      : html`<p class="hint">Черновик совпадает с действующей версией справочников.</p>`,
    footer: html`<button class="btn btn-primary" data-ok>Закрыть</button>`,
    onMount(m) { m.querySelector('[data-ok]').onclick = closeModal; },
  });
}

/* Фактическая дата применения: версия выбирается по дате НАЧАЛА периода
   (base_version(period.start)), поэтому любая дата внутри периода означает
   «с начала следующего» — показываем честно, до публикации (дефект D25). */
export function settingsAppliesFrom(validFrom, granularity) {
  const d = new Date(`${validFrom}T12:00:00`);
  if (Number.isNaN(d.getTime())) return null;
  if (d.getDate() === 1) return validFrom;
  if (granularity === 'half_month' && d.getDate() <= 16) return validFrom.slice(0, 8) + '16';
  const n = new Date(d.getFullYear(), d.getMonth() + 1, 1);
  return `${n.getFullYear()}-${String(n.getMonth() + 1).padStart(2, '0')}-01`;
}

function settingsPublishModal() {
  const draft = settingsUI.draft;
  // Без действующей версии или черновика settingsDiff также вернёт пустой список.
  const lines = settingsDiff(settingsPayload(), draft);
  if (!lines.length) return toast('Черновик не отличается от действующей версии', 'warn');
  const today = todayISO();
  const first = settingsAppliesFrom(today, draft.period_granularity);
  const gran = draft.period_granularity || 'month';
  openModal({
    title: 'Опубликовать версию справочников', wide: true,
    subtitle: `${lines.length} ${plural(lines.length, 'правка', 'правки', 'правок')}`,
    body: html`
      <div class="wizard-steps">
        <div class="ws on"><b>1 · Что меняем</b>черновик справочников</div>
        <div class="ws on"><b>2 · С какой даты</b>любая дата</div>
        <div class="ws"><b>3 · Проверка</b>проверьте замечания</div>
      </div>
      <div class="settings-list" style="max-height:34vh;overflow:auto">
        ${[...new Set(lines.map(l => l.block))].map(block => html`<div>
          <div class="opt-group-title">${block}</div>
          ${lines.filter(l => l.block === block).map(l =>
            html`<div class="kv"><span class="v" style="text-align:left;font-weight:600">${l.text}</span></div>`)}
        </div>`)}
      </div>
      <div class="grid-2" style="margin-top:14px">
        <label class="field"><span>Действует с</span><input type="date" id="pb-from" .value=${first}>
          <div class="hint">Настройки применятся к периодам, которые начнутся с этой даты или позже.</div></label>
        <label class="field"><span>Комментарий (обязателен)</span><input type="text" id="pb-note"
          placeholder="что и почему меняем — текст попадёт в историю версий"></label>
      </div>
      <div class="preview" id="pb-preview"></div>
      <p class="hint">Чтобы обновить последний закрытый период, укажите дату начала этого периода или раньше.
        После публикации нажмите «Пересчитать» в «Управленческом табеле».</p>`,
    footer: html`<button class="btn btn-ghost" data-cancel>Отмена</button>
             <button class="btn btn-primary" data-save>Опубликовать</button>`,
    onMount(m) {
      const from = m.querySelector('#pb-from');
      const note = m.querySelector('#pb-note');
      const preview = m.querySelector('#pb-preview');
      const health = settingsUI.health;
      const lastClosed = health?.periods?.last_closed_start || null;
      const cur = health?.periods?.current || null;
      const draw = () => {
        const v = from.value || today;
        const applies = settingsAppliesFrom(v, gran);
        const rows = [
          ['Указана дата', dateRu(v)],
          ['Фактически применится', html`к периодам, начинающимся с <b>${dateRu(applies)}</b>`],
        ];
        if (cur && applies > cur.end) {
          rows.push([`Текущий период (${dateRu(cur.start)}–${dateRu(cur.end)})`,
            'считается по прежней версии — дата лежит внутри него']);
        } else if (cur && applies <= cur.start) {
          rows.push([`Текущий период (${dateRu(cur.start)}–${dateRu(cur.end)})`,
            html`<b style="color:var(--warn)">будет пересчитан по новой версии</b>`]);
        }
        if (lastClosed) {
          const lc = health?.periods?.last_closed;
          const who = lc && !lc.complete ? ` (закрыт у ${lc.closed_count} из ${lc.total})` : '';
          rows.push(['Последний закрытый период', applies <= lastClosed
            ? html`<b style="color:var(--warn)">начинается ${dateRu(lastClosed)}${who} — нужен явный пересчёт в «Управленческом табеле»</b>`
            : `начинается ${dateRu(lastClosed)}${who} — не затрагивается`]);
        }
        render(html`${rows.map(([k, val]) => html`<div class="row"><span class="k">${k}</span><span>${val}</span></div>`)}`, preview);
      };
      from.onchange = draw; draw();
      m.querySelector('[data-cancel]').onclick = closeModal;
      m.querySelector('[data-save]').onclick = async () => {
        if (!note.value.trim()) return toast('Напишите комментарий: зачем меняется конфигурация', 'warn');
        if (!from.value) return toast('Укажите дату вступления', 'warn');
        try {
          const r = await api('/api/engine-settings', { method: 'PUT', body: {
            valid_from: from.value, payload: settingsUI.draft, note: note.value.trim(),
            base_version_id: settingsUI.engine?.latest_id ?? null } });
          closeModal();
          toast(`Настройки опубликованы. Действуют с ${dateRu(r.applies_from)}`
            + (r.period?.closed ? ' (период закрыт — нужен пересчёт)' : ''), 'ok');
          await settingsRefresh({ clearDraft: true });
        } catch (e) { toast(e.message, 'err'); }
      };
    },
  });
}

/* ─────────────────────────── здоровье конфигурации ─────────────────────────── */
/* то же шаблоном */
export function settingsHealthBannerView(health) {
  const checks = health?.checks || [];
  if (!checks.length) {
    return html`<div class="health ok"><b>Конфигурация здорова</b>
      <ul><li>Замечаний к настройкам на ${dateRu(health?.on)} нет</li></ul></div>`;
  }
  const errors = checks.filter(c => c.level === 'error');
  const warns = checks.filter(c => c.level !== 'error');
  return html`<div class=${`health ${errors.length ? 'bad' : ''}`}>
    <b>${errors.length
      ? `${errors.length} ${plural(errors.length, 'ошибка', 'ошибки', 'ошибок')} конфигурации — расчёт остановится`
      : `${warns.length} ${plural(warns.length, 'предупреждение', 'предупреждения', 'предупреждений')}`}</b>
    <ul>${checks.slice(0, 12).map(c => {
      const tab = c.code === 'APP-SVC-NO-CHANNEL' ? 'services' : undefined;
      const title = tab ? 'Открыть службы' : settingsTitle(c.screen);
      return html`<li><span>${c.level === 'error' ? '⛔' : '⚠'} ${c.text}</span>
        ${title && settingsScreenAllowed(c.screen) ? html`<button data-go=${c.screen}
          @click=${() => settingsGo(c.screen, { tab })}>${title} →</button>` : nothing}</li>`;
    })}
      ${checks.length > 12 ? html`<li><span>… и ещё ${checks.length - 12}</span></li>` : nothing}</ul></div>`;
}

/* ══════════════════════════════════════════════════════════════════════
   ПОИСК ПО НАСТРОЙКАМ
   ══════════════════════════════════════════════════════════════════════ */
function settingsSearchIndex() {
  const out = [];
  const screens = settingsScreens().filter(s => s.id && (!s.perm || can(s.perm)));
  const allowed = new Set(screens.map(s => s.id));
  screens.filter(s => !s.navParent).forEach(s => out.push({
    title: s.title, hint: s.external ? 'отдельная вкладка приложения' : 'под-раздел настроек',
    screen: s.id, external: s.external || null }));
  if (allowed.has('access') && can('tasks.rules') && state.user?.role === 'admin' && !state.user.impersonated) {
    out.push({ title: 'Правила задач', hint: 'Кто может ставить задачи', keywords: 'назначение задач исполнителям',
      screen: 'access', tab: 'task-rules' });
  }
  const p = settingsPayload();
  if (p) {
    Object.keys(p.day_code_policy || {}).forEach(c => out.push({
      title: `Код Табеля «${c}»${p.day_code_policy[c].title ? ' — ' + p.day_code_policy[c].title : ''}`,
      hint: 'справочник кодов', screen: 'codes', tab: 'codes' }));
    Object.keys(p.windows || {}).forEach(k => out.push({
      title: `Значение и окно «${k}»`,
      hint: `${settingsHm(p.windows[k].start_minute)}–${settingsHm(p.windows[k].end_minute)}`, screen: 'codes', tab: 'windows' }));
    Object.keys(p.weights || {}).forEach(k => out.push({
      title: `Вес кода УТ «${k}» = ${p.weights[k]}`, hint: 'переработка и банк часов', screen: 'calc' }));
    (p.groups || []).forEach(g => out.push({ title: `Группа «${g}»`, hint: 'группы сотрудников', screen: 'groups' }));
    out.push({ title: 'Лимит опоздания', keywords: 'опоздание ранний уход', hint: `${p.late_limit_minutes} мин`, screen: 'calc', section: 'cl-late' });
    out.push({ title: 'Шаг расчёта', hint: `${p.step_minutes} мин`, screen: 'calc', section: 'cl-step' });
    out.push({ title: 'Период расчёта', hint: settingsGranularityText(p.period_granularity), screen: 'calc', section: 'cl-gran' });
    out.push({ title: 'Часовой пояс', hint: String(p.tz || ''), screen: 'calc', section: 'cl-tz' });
    out.push({ title: 'Категории ДЯ/ДН', hint: 'дневные и ночные часы', screen: 'calc' });
    out.push({ title: 'Порядок каскада и размещения', hint: 'учёт переработки и недостачи', screen: 'calc' });
  }
  SETTINGS_MODS.forEach(m => out.push({ title: m.title, hint: m.what, screen: 'pay' }));
  /* Справочники группы «Объект» — статические записи: содержимое
     экраны подгружают сами, а найти их поиском можно уже отсюда. */
  out.push(
    { title: 'Каналы доставки', hint: 'Telegram и почта', keywords: 'рассылка сообщения уведомления smtp',
      screen: 'notify', section: 'notify-channels' },
    { title: 'Зоны ночного обхода', hint: 'справочник обхода: зоны, объекты', screen: 'night', tab: 'areas' },
    { title: 'Чек-листы зон', hint: 'шаблон зоны и индивидуальные пункты объекта', screen: 'night', tab: 'items' },
    { title: 'Ответственные службы', hint: 'получатели недостатков: чат и почта', screen: 'night', tab: 'services' },
    { title: 'Парк электрокаров', hint: 'кары: карточка, архив', screen: 'cars', section: 'cars-fleet' },
    { title: 'Места стоянки', hint: 'справочник мест электрокаров', screen: 'cars', section: 'cars-locations' },
    { title: 'Медиа и хранение', hint: 'размер и срок хранения фото и видео', screen: 'notify', section: 'notify-media' },
  );
  (settingsUI.data?.items || []).forEach(i => out.push({
    title: i.description || i.key, hint: 'правила объекта', screen: 'docs', section: `rule-${i.key}` }));
  (state.shiftTypes || []).forEach(s => out.push({
    title: `${s.kind === 'work' ? 'Смена' : 'Отсутствие'} «${s.name}»`, hint: `${s.code}`, screen: 'shifts' }));
  state.docKinds.forEach(k => out.push({
    title: `Вид заявления «${k.name}»`, hint: k.code, screen: 'docs' }));
  return out.filter(x => allowed.has(x.screen));
}

function settingsSearchPalette() {
  const index = settingsSearchIndex();
  openModal({
    title: 'Поиск по настройкам', wide: true,
    body: html`<div class="search-palette">
      <input type="search" id="sp-q" aria-label="Что найти" placeholder="Например, опоздание или правила задач" autocomplete="off">
      <div class="res" id="sp-res"></div></div>`,
    onMount(m) {
      const q = m.querySelector('#sp-q'), res = m.querySelector('#sp-res');
      let list = [];
      let sel = 0;
      const pick = x => {
        if (!x) return;
        closeModal();
        settingsGo(x.screen, { ...x, focus: true });
      };
      const draw = () => render(list.length ? html`${list.slice(0, 40).map((x, i) => html`<button data-i=${i} class=${i === sel ? 'sel' : ''}
          @click=${() => pick(x)}>
          <span><b>${x.title}</b><br><small style="color:var(--muted-2)">${x.hint || ''}</small></span>
          <small>${settingsTitle(x.screen) || ''}${x.external ? ' ↗' : ''}</small></button>`)}`
        : html`<p class="hint" style="padding:10px">Ничего не найдено</p>`, res);
      const filter = () => {
        const normalize = value => value.toLowerCase().replaceAll('ё', 'е');
        const words = normalize(q.value).trim().split(/\s+/).filter(Boolean);
        list = index.filter(x => {
          const text = normalize([x.title, x.hint, x.keywords, settingsTitle(x.screen)].join(' '));
          return words.every(word => text.includes(word));
        });
        sel = 0;
        draw();
      };
      q.oninput = filter;
      q.onkeydown = e => {
        const shown = Math.min(list.length, 40);
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          sel = Math.min(shown - 1, Math.max(0, sel + (e.key === 'ArrowDown' ? 1 : -1)));
          draw();
          $$('[data-i]', res)[sel]?.scrollIntoView({ block: 'nearest' });
        } else if (e.key === 'Enter') { e.preventDefault(); pick(list[sel]); }
      };
      filter(); q.focus();
    },
  });
}
