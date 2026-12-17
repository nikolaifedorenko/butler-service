import { validatePasswords } from './passwords.js';
/* ══════════════════════════════════════════════════════════════════════
   TimeTrack — веб-интерфейс (SPA без сборки), светлая тема
   Состав меню и экранов Настроек — из манифестов модулей (app/modules/<имя>/manifest.py,
   приходит в /api/auth/me уже по правам); файлы разделов регистрируют свои загрузчики
   через registerModule. Права доступа и Журнал
   аудита — экраны Настроек (группа «Администрирование»), navigate('access'/'audit') работает.
   Ядро (утилиты, api, состояние, модалки) вынесено в core.js — подключается раньше этого файла.
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

import { $, $$, adoptAuthContext, api, authContextIsCurrent, authContextSnapshot, closeDrawer, closeModal, getCookie,
  expireAuthContext, initials, loadMediaLimits, openDrawer, openModal, publishAuthContext, roleTitle, setLoginHandler, state,
  subscribeAuthContext, subscribeSessionRejection, syncServerClock, toast, todayISO } from './core.js';
import { html, mount, nothing, render } from './ui/html.js';
import { initRecovery } from './modules/recovery.js';
import { MODULE_VIEWS } from './registry.js';
import { close as closePalette, paletteBoot, paletteInit, togglePalette } from './ui/palette.js';
/* ───────────────────────────── вкладки ───────────────────────────── */
const ICONS = {
  sections: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  today: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  grafik: '<svg viewBox="0 0 24 24"><path d="M12 3l8 4.4-8 4.4-8-4.4z" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><path d="M4.6 12L12 16l7.4-4" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/><path d="M4.6 16.4L12 20.4l7.4-4" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/></svg>',
  schedule: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M3 10h18M8 3v4M16 3v4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  attendance: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.4" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M5 20c1.2-3.6 3.9-5.4 7-5.4s5.8 1.8 7 5.4" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/></svg>',
  marks: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.4" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M5 20c1.2-3.6 3.9-5.4 7-5.4s5.8 1.8 7 5.4" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/><circle cx="19" cy="6" r="2.4" fill="currentColor"/></svg>',
  fact: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 7v5l3.5 2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/><path d="M3.5 9.5h3M17.5 14.5h3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  onwork: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" fill="none"/><circle cx="12" cy="12" r="3.6" fill="currentColor"/><path d="M12 3v2.2M12 18.8V21M3 12h2.2M18.8 12H21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  timesheet: '<svg viewBox="0 0 24 24"><path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><path d="M9 8h6M9 12h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  employees: '<svg viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M3 20c.9-3.3 3.2-5 6-5s5.1 1.7 6 5" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/><path d="M16 11h5M18.5 8.5v5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  me: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 7v5l3.5 2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/></svg>',
  night: '<svg viewBox="0 0 24 24"><path d="M20 13.5A8.5 8.5 0 0 1 10.5 4 8.5 8.5 0 1 0 20 13.5z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/></svg>',
  stays: '<svg viewBox="0 0 24 24"><rect x="3.5" y="3.5" width="17" height="17" rx="2.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M9.3 3.5v17M14.7 3.5v17M3.5 9.3h17M3.5 14.7h17" stroke="currentColor" stroke-width="1.6"/></svg>',
  mystays: '<svg viewBox="0 0 24 24"><circle cx="12" cy="7.6" r="3.3" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M5 20c1.2-3.6 3.9-5.4 7-5.4 1.6 0 3 .4 4.2 1.2" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/><path d="M17.6 15.2l.9 1.9 2 .3-1.5 1.4.4 2-1.8-1-1.8 1 .4-2-1.5-1.4 2-.3z" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linejoin="round"/></svg>',
  guests: '<svg viewBox="0 0 24 24"><circle cx="9" cy="7.6" r="3.2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M3.5 20c1-3.4 3-5.2 5.5-5.2s4.5 1.8 5.5 5.2" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/><path d="M15.5 8.5h5M15.5 12.5h5M15.5 16.5h3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  tasks: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="4" width="14" height="16" rx="2"/><path d="m8.5 12 2.2 2.2 4.8-4.8"/></svg>',
  guestevents: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="15.5" rx="2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M3.5 10h17M8 3.5v3M16 3.5v3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="12" cy="15.25" r="2" fill="currentColor"/></svg>',
  cars: '<svg viewBox="0 0 24 24"><path d="M4 16v-3.2L6.2 8h11.6L20 12.8V16" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><rect x="3" y="15" width="18" height="4.5" rx="1.6" stroke="currentColor" stroke-width="1.8" fill="none"/><circle cx="7.3" cy="17.2" r="1" fill="currentColor"/><circle cx="16.7" cy="17.2" r="1" fill="currentColor"/></svg>',
  mgmt: '<svg viewBox="0 0 24 24"><rect x="4" y="3" width="16" height="18" rx="2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M8 8h8M8 12h8M8 16h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M15.5 16.5l1.5 1.5 3-3" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  access: '<svg viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><circle cx="12" cy="11" r="2.2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 13.2V16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  audit: '<svg viewBox="0 0 24 24"><path d="M6 3h9l4 4v14H6z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><path d="M9 11h7M9 15h7M9 7h4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  settings: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 3v2.5M12 18.5V21M4.2 7.5l2.2 1.3M17.6 15.2l2.2 1.3M4.2 16.5l2.2-1.3M17.6 8.8l2.2-1.3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
};

/* Иконка пункта меню: ICONS — собственные постоянные строки с svg (не данные сервера), узел
   разбирается DOM-ом, каждый раз новый. */
const icon = id => (ICONS[id] ? document.createRange().createContextualFragment(ICONS[id]) : nothing);

/* Права приходят с сервера (/api/auth/me → permissions): роль + группы + индивидуальные. */
export function can(perm) { return state.perms.includes(perm); }

export { MODULE_SCREENS, registerModule } from './registry.js';

/* «График» — один пункт меню с четырьмя слоями (modules/grafik.js). */
/* старые имена разделов — алиасы слоёв: navigate('timesheet') и др. продолжают
   работать (переходы из модалок, сценарии, смоук harness) */
const GRAFIK_ALIAS = { timesheet: 'grafik', schedule: 'grafik', fact: 'grafik', mgmt: 'grafik' };

/* Пункты меню — из манифестов модулей (MenuItem), сервер уже отфильтровал их по правам. */
/* «Сегодня» — первый пункт для всех: набор блоков внутри зависит от прав (modules/today.js) */
const TODAY_TAB = { id: 'today', title: 'Сегодня' };
function visibleTabs() { return [TODAY_TAB, ...state.menu]; }

const MOBILE_DEFAULTS = {
  employee: ['mystays', 'night', 'cars'],
  supervisor: ['mystays', 'night', 'stays'],
  manager: ['stays', 'grafik', 'marks'],
  admin: ['stays', 'grafik', 'settings'],
};
const MOBILE_SLOTS = ['Первая вкладка', 'Вторая вкладка', 'Третья вкладка'];
const MOBILE_LABELS = { cars: 'Кары' };
const mobilePreferenceKey = () => `butler.mobile-tabs.v1.${state.user.id}`;

function defaultMobileIds(available) {
  return [...new Set([...(MOBILE_DEFAULTS[state.user.role] || []), ...available.map(tab => tab.id)])]
    .filter(id => available.some(tab => tab.id === id)).slice(0, MOBILE_SLOTS.length);
}

function mobileIds(available) {
  if (state.user.impersonated) return defaultMobileIds(available);
  try {
    const saved = JSON.parse(localStorage.getItem(mobilePreferenceKey()));
    if (Array.isArray(saved)) {
      return MOBILE_SLOTS.map((_, slot) => {
        const id = saved[slot];
        return saved.indexOf(id) === slot && available.some(tab => tab.id === id) ? id : '';
      });
    }
  } catch { /* настройки по умолчанию, если хранилище недоступно */ }
  return defaultMobileIds(available);
}

function configureMobileTabs(available) {
  let draft = mobileIds(available);
  const form = html`<div id="mobile-tabs-picker"></div>`;
  openModal({ title: 'Быстрые вкладки', body: form,
    subtitle: 'Выберите до трёх разделов для нижней панели.',
    footer: html`<button class="btn btn-ghost" data-default>Вернуть набор по роли</button>
      <button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(dialog) {
      const picker = $('#mobile-tabs-picker', dialog);
      const paint = () => render(MOBILE_SLOTS.map((label, index) => html`<label class="field"><span>${label}</span>
        <select @change=${e => { draft[index] = e.target.value; paint(); }}>
          <option value="" ?selected=${!draft[index]}>Не закреплять</option>
          ${available.map(tab => html`<option value=${tab.id} ?selected=${draft[index] === tab.id}
            ?disabled=${draft.some((id, slot) => slot !== index && id === tab.id)}>${tab.title}</option>`)}
        </select></label>`), picker);
      $('[data-default]', dialog).onclick = () => { draft = defaultMobileIds(available); paint(); };
      $('[data-save]', dialog).onclick = () => {
        const slots = MOBILE_SLOTS.map((_, slot) => draft[slot] || '');
        try { localStorage.setItem(mobilePreferenceKey(), JSON.stringify(slots)); }
        catch { toast('Не удалось сохранить настройки панели.', 'err'); return; }
        renderNav();
        closeModal();
      };
      paint();
    },
  });
}

function mobileCatalog(tabs, activeView) {
  openDrawer({ title: 'Разделы', returnFocusTo: () => $('#mobile-sections'),
    body: html`<nav class="mobile-catalog" aria-label="Все разделы">${tabs.map(tab => html`<button type="button"
      class=${`nav-item${tab.id === activeView ? ' active' : ''}`} aria-current=${tab.id === activeView ? 'page' : nothing}
      @click=${() => { closeDrawer(); navigate(tab.id); }}>${icon(tab.id)}<span>${tab.title}</span></button>`)}</nav>`,
    footer: !state.user.impersonated && tabs.length > 1 ? html`<button class="btn btn-sm"
      @click=${() => configureMobileTabs(tabs.slice(1))}>Настроить панель</button>` : nothing,
  });
}

let sidebarCompact = null;
const sidebarPreferenceKey = () => `butler.sidebar.v1.${state.user.id}`;

function readSidebarPreference() {
  if (state.user.impersonated) return null;
  try {
    const value = localStorage.getItem(sidebarPreferenceKey());
    return value === 'compact' ? true : value === 'expanded' ? false : null;
  } catch { return null; }
}

function sidebarIsCompact() {
  // До первого выбора Настройки освобождают место для своего меню разделов.
  return sidebarCompact ?? (state.view === 'settings');
}
const inSettings = view => view === 'settings' || view === 'access' || view === 'audit';
let hideNavTooltipTimer;
const navTooltip = $('#sidenav-tooltip');
function hideNavTooltip() {
  clearTimeout(hideNavTooltipTimer);
  navTooltip.classList.add('hidden');
}
function showNavTooltip(button, title) {
  hideNavTooltip();
  if (!$('#sidenav').classList.contains('compact')) return;
  const bounds = button.getBoundingClientRect();
  navTooltip.textContent = title;
  navTooltip.style.left = `${bounds.right + 10}px`;
  navTooltip.style.top = `${bounds.top + bounds.height / 2}px`;
  navTooltip.classList.remove('hidden');
}

function applySidebarNavigation() {
  const fold = $('#sidenav-fold');
  const compact = sidebarIsCompact();
  $('#sidenav').classList.toggle('compact', compact);
  fold.setAttribute('aria-expanded', String(!compact));
  const name = compact ? 'Развернуть основное меню' : 'Свернуть основное меню';
  fold.setAttribute('aria-label', name);
  fold.title = name;
  hideNavTooltip();
}

$('#sidenav-fold').onclick = () => {
  if (!state.user) return;
  sidebarCompact = !sidebarIsCompact();
  if (!state.user.impersonated) {
    try { localStorage.setItem(sidebarPreferenceKey(), sidebarCompact ? 'compact' : 'expanded'); }
    catch { /* Сворачивание действует до выхода даже без хранилища. */ }
  }
  applySidebarNavigation();
};
navTooltip.onpointerenter = () => clearTimeout(hideNavTooltipTimer);
navTooltip.onpointerleave = hideNavTooltip;
$('#sidenav').addEventListener('scroll', () => {
  const focused = $('#sidenav .nav-item:focus-visible');
  if (focused && !navTooltip.classList.contains('hidden')) showNavTooltip(focused, focused.getAttribute('aria-label'));
  else hideNavTooltip();
}, { passive: true });
window.addEventListener('resize', hideNavTooltip);
document.addEventListener('keydown', event => { if (event.key === 'Escape') hideNavTooltip(); });

function renderNav() {
  const tabs = visibleTabs();
  /* «Права доступа» и «Журнал аудита» открываются из Настроек (external-экраны):
     их содержимое — отдельные view, но в меню подсвечиваем «Настройки», откуда пришли. */
  const activeView = inSettings(state.view) ? 'settings' : state.view;
  const sidebar = $('#sidenav');
  const focusedView = $('.nav-item:focus-visible', sidebar)?.dataset.view;
  applySidebarNavigation();
  sidebar.querySelectorAll('.nav-item').forEach(el => el.remove());
  const foot = $('#sidenav-foot');
  tabs.forEach(t => {
    const b = document.createElement('button');
    b.className = 'nav-item' + (activeView === t.id ? ' active' : '');
    b.dataset.view = t.id;
    b.setAttribute('aria-label', t.title);
    if (activeView === t.id) b.setAttribute('aria-current', 'page');
    render(html`${icon(t.id)}<span>${t.title}</span>`, b);
    b.onclick = () => navigate(t.id);
    b.onfocus = b.onpointerenter = () => showNavTooltip(b, t.title);
    b.onblur = hideNavTooltip;
    b.onpointerleave = () => {
      if (!b.matches(':focus-visible')) hideNavTooltipTimer = setTimeout(hideNavTooltip, 150);
    };
    sidebar.insertBefore(b, foot);
    if (t.id === focusedView) b.focus({ preventScroll: true });
  });
  const quickTabs = [TODAY_TAB, ...mobileIds(tabs.slice(1)).map(id => tabs.find(tab => tab.id === id))];
  const inCatalog = !quickTabs.some(tab => tab?.id === activeView);
  render(html`${quickTabs.map((t, index) => t ? html`<button type="button" data-view=${t.id}
    class=${activeView === t.id ? 'active' : ''} style=${`grid-column:${index + 1}`} aria-label=${t.title}
    aria-current=${activeView === t.id ? 'page' : nothing}
    @click=${() => navigate(t.id)}>${icon(t.id)}<span>${MOBILE_LABELS[t.id] || t.title}</span></button>` : nothing)}
    <button type="button" id="mobile-sections" class=${inCatalog ? 'active' : ''} aria-current=${inCatalog ? 'true' : nothing}
      aria-haspopup="dialog" @click=${() => mobileCatalog(tabs, activeView)}>${icon('sections')}<span>Разделы</span></button>`,
  mount($('#tabbar')));
  render(html`Учёт кратен шагу (по умолчанию 1 ч)<br><span id="nav-categories"></span>Часы — по календарным дням`, mount(foot));
  renderCategoryFooter(state.timeCategories);
}

/* Категории времени в подвале меню — из настроек периода, когда их прислал Факт;
   раньше здесь были зашиты 22:00–06:00. */
export function renderCategoryFooter(categories) {
  if (categories && categories.length) state.timeCategories = categories;
  const el = $('#nav-categories');
  if (!el) return;
  render(state.timeCategories
    ? html`${state.timeCategories.map(c => `${c.code} ${c.start}–${c.end}`).join(' · ')}<br>` : nothing, mount(el));
}

/* Открыть конкретный экран Настроек из другого раздела:
   «Справочник» в «Ночном отчёте» и «+ Кар»/«Места» в «Электрокарах» больше не
   открывают свои модалки — единственное место правки справочника здесь.
   Hash читает loadSettings при входе в раздел. */
export function settingsOpen(screenId) {
  history.replaceState(null, '', `#/settings/${screenId}`);
  navigate('settings');
}

const settingsHash = /^#\/settings\/[a-z_-]+(?:\/[a-z_-]+)?$/;
const settingsAddress = () => settingsHash.test(location.hash) && state.menu.some(item => item.id === 'settings');
window.addEventListener('hashchange', () => {
  if (state.user && settingsAddress()) navigate('settings');
});

export function navigate(view) {
  if (!state.user) return;
  if (view === 'access' || view === 'audit') {
    if (state.menu.some(item => item.id === 'settings')) settingsOpen(view);
    return;
  }
  if (view !== 'settings' && location.hash.startsWith('#/settings/')) {
    history.replaceState(null, '', location.pathname + location.search);
  }
  if (GRAFIK_ALIAS[view]) { state.grafikLayer = view; view = GRAFIK_ALIAS[view]; }
  if (state.view !== view) {
    if ($('#modal #task-create-form')) closeModal();
    if ($('#drawer [data-task-detail], #drawer #task-create-form')) closeDrawer();
  }
  state.view = view;
  $$('.view').forEach(v => v.classList.remove('active'));
  let el = $(`#view-${view}`);
  if (!el && MODULE_VIEWS[view]) {     // раздел нового модуля: контейнер не нужно вписывать в index.html
    el = document.createElement('section');
    el.id = `view-${view}`; el.className = 'view';
    $('main.content').appendChild(el);
  }
  if (el) el.classList.add('active');
  renderNav();
  clearTimers();
  /* Загрузчики регистрируют файлы разделов (registerModule) прямыми ссылками — линтер ловит
     отсутствующую функцию (no-undef); раньше здесь был `window[fnName]`, и потерянный
     loadNight не видел ни один инструмент. Если файл раздела не загрузился (старый кэш,
     ошибка в файле) или загрузчик упал — вместо пустого экрана заглушка с причиной. */
  const run = MODULE_VIEWS[view] || (() => {
    if (!el) return;
    render(html`<div class="panel"><h3 class="panel-title">Раздел недоступен</h3>
      <p class="hint">Выберите другой раздел в меню.</p></div>`, mount(el));
  });
  Promise.resolve().then(run).catch(err => {
    console.error(err);
    render(html`<div class="panel"><h3 class="panel-title">Раздел не загрузился</h3>
      <p class="hint">Повторите загрузку. Если проблема возникнет снова, обратитесь к администратору.</p>
      <button class="btn btn-primary" type="button" @click=${() => navigate(view)}>Повторить</button></div>`, mount(el));
  });
}

window.addEventListener('unhandledrejection', e => {
  console.error('unhandled:', e.reason);
  toast('Не удалось завершить действие. Обновите страницу и проверьте результат.', 'err');
});
function clearTimers() {
  state.timers.forEach(t => clearInterval(t)); state.timers = [];
  pollers.length = 0;
}
/* Периодическое обновление раздела. Создавать ОДИН раз при открытии раздела (не в render/fetch —
   иначе каждый тик добавляет новый интервал и их число удваивается). В фоне не опрашиваем. */
const pollers = [];
/* Интервалы опроса разделов, мс (HARD-02: раньше числа были разбросаны по модулям).
   Доска и «Мои отметки» живые — 30 с; ночной обход и кары меняются реже — 60 с. */
const POLL_MS = { marks: 30000, me: 30000, night: 60000, cars: 60000 };
export function poll(view, fn, ms = POLL_MS[view] || 30000) {
  if (pollers.some(x => x.view === view)) return;   // повторный вызов loadX() не плодит интервалы
  const tick = () => { if (state.view === view && !document.hidden) fn(); };
  state.timers.push(setInterval(tick, ms));
  pollers.push({ view, fn });
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  // вернулись в приложение — сразу освежаем текущий раздел, не дожидаясь тика
  const p = pollers.filter(x => x.view === state.view).pop();
  if (p) p.fn();
});

/* ───────────────────────────── вход ───────────────────────────── */

let resetScreens;
let loadTaskActions;

function deactivateShell() {
  state.user = null;
  $('#app').classList.add('hidden');
  clearTimers();
  closeModal();
  closeDrawer();
  closePalette();
  $('#toast-host').replaceChildren();
  applyMe({});
  for (const id of ['#user-name', '#user-avatar', '#user-role']) $(id).textContent = '';
  resetUserViewState();
  renderSchemaBanner(null);
}

export function showLogin() {
  $('#security-entry').classList.remove('hidden');
  clearFactor();
  $("#login-form").classList.remove("hidden");
  deactivateShell();
  $('#login-screen').classList.remove('hidden');
  $('#login-password').value = '';   // после выхода форма логина пустая
}

/* Ответ /api/auth/me → права и роли. Роли — данные сервера (ADR-0011): названия своих ролей
   и список ролей, которые пользователь вправе назначать (иерархия считается там же). */
export function applyMe(me) {
  state.perms = me.permissions || [];
  state.menu = me.menu || [];
  state.settingsScreens = me.settings_screens || [];
  state.roleTitles = Object.fromEntries((me.roles || []).map(r => [r.code, r.title]));
  state.assignableRoles = me.assignable_roles || [];
}

export async function loadPerms() {
  const started = authContextSnapshot();
  try {
    const me = await api('/api/auth/me', { silent: true });
    if (authContextIsCurrent(started) && me.auth_context === started.context) applyMe(me);
  } catch { if (authContextIsCurrent(started)) applyMe({}); }
}

function startView() {
  /* Стартовый экран — «Сегодня»; у него свой набор блоков для каждой роли.
     Прежний выбор «Мои отметки» для сотрудника теперь внутри «Сегодня» (кнопка «Пришёл / Ушёл»). */
  return 'today';
}

function resetUserCalendar(localTime) {
  syncServerClock(localTime);
  const today = todayISO();
  const [year, month] = today.split('-').map(Number);
  state.year = year;
  state.month = month;
  state.attDate = today;
  state.dpYear = year;
}

/* Сброс состояния при смене пользователя (вход, вход/выход из режима
   «посмотреть глазами сотрудника»): выход не перезагружает страницу, поэтому
   кэши и DOM разделов не должны доставаться следующему пользователю.
   Сброс полный: кэши справочников, сетки, фильтры, позиция UI, fact-поля, employees, grafikLayer,
   вкладки «Графика» и состояния разделов не переживают смену
   пользователя. loadDirectory и загрузчики
   разделов наполнят всё заново при входе. */
export function resetUserViewState(localTime) {
  sidebarCompact = null;
  hideNavTooltip();
  state.factMode = null; state.factMonth = null; state.factDay = null;
  state.factEmp = null; state.factFrom = null; state.factTo = null;
  state.employees = [];
  /* Кэши справочников: у сотрудника loadDirectory не вызывается — в памяти не
     должно оставаться данных предыдущего менеджера. */
  state.shiftTypes = []; state.departments = []; state.subdivisions = [];
  state.docKinds = []; state.docPlaceholders = {}; state.tabelCodes = [];
  state.grid = null; state.timesheet = null; state.status = null;
  state.doc = null; state.tabel = null; state.pendingTabelCell = null; state.factDayData = null;
  state.enginePayload = null; state.mgmt = null; state.mgmtHalf = null; state.timeCategories = null;
  state.access = null; state.accessTab = 'roles';
  state.auditQ = { q: '', action: '', actor: '', date_from: '', date_to: '', offset: 0 };
  state.filterDept = 'all'; state.filterText = ''; state.expanded = new Set();
  resetUserCalendar(localTime);
  state.grafikLayer = null;
  resetScreens();
  /* DOM разделов — в начальное пустое состояние: в index.html все .view пустые,
     их рисуют загрузчики при открытии; каркас #view-grafik восстановит
     mount() в modules/grafik.js. Прежняя очистка одного
     #grafik-tabs оставляла чужую разметку остальных разделов до первого открытия. */
  $$('.view').forEach(v => v.replaceChildren());
}

export function renderSchemaBanner(chk) {
  const el = $('#schema-banner');
  if (!chk || chk.ok !== false) { el.classList.add('hidden'); el.replaceChildren(); return; }
  render(html`<div class="sb-text"><b>Часть функций может быть недоступна.</b> Обратитесь к администратору.</div>
    <button class="icon-btn" data-schema-close title="Скрыть до следующего входа" aria-label="Скрыть"
      @click=${() => el.classList.add('hidden')}>✕</button>`, mount(el));
  el.classList.remove('hidden');
}

async function refreshSchemaBanner(auth) {
  try {
    const check = await api('/api/selfcheck', { silent: true, allow401: true });
    if (authContextIsCurrent(auth)) renderSchemaBanner(check);
  } catch { /* самодиагностика недоступна — не критично */ }
}

async function enterApp(me, view = startView()) {
  resetUserViewState(me.server_time_local);
  applyMe(me);
  sidebarCompact = readSidebarPreference();
  $('#login-screen').classList.add('hidden');
  $('#app').classList.remove('hidden');
  renderUserChip();
  renderSchemaBanner(null);
  void refreshSchemaBanner(authContextSnapshot());
  if (can('employees.view')) {        // справочник — по праву, а не по роли (UI-02)
    try {
      await loadDirectory();
    } catch (e) {
      // справочник не загрузился — не блокируем интерфейс: разделы покажут свои ошибки
      console.error(e);
      toast('Справочники не загрузились. Обновите страницу.', 'err');
    }
  }
  if (state.user !== me.user) return;
  const taskId = takeTaskLink();
  if (taskId && (can('tasks.view') || can('tasks.assign'))) {
    const auth = authContextSnapshot();
    try {
      const { requestTask } = await loadTaskActions();
      if (!authContextIsCurrent(auth)) return;
      if (requestTask(taskId)) { navigate('tasks'); return; }
    } catch (error) {
      if (!authContextIsCurrent(auth)) return;
      console.warn('Ссылка на задачу:', error);
      toast('Не удалось открыть задачу.', 'err');
    }
  }
  navigate(view === 'today' && settingsAddress() ? 'settings' : view);
}

export function renderUserChip() {
  const u = state.user;
  $('#user-name').textContent = u.name;
  $('#user-role').textContent = roleTitle(u.role);
  $('#user-avatar').textContent = initials(u.name);
  $('#impersonation-bar').classList.toggle('hidden', !u.impersonated);
}

export async function loadDirectory() {
  const started = authContextSnapshot();
  const [emps, types] = await Promise.all([api('/api/employees'), api('/api/shift-types')]);
  if (!authContextIsCurrent(started)) return;
  state.employees = emps;
  state.shiftTypes = types;
  try {
    const [deps, subs] = await Promise.all([api('/api/departments', { silent: true }),
                                            api('/api/subdivisions', { silent: true })]);
    if (!authContextIsCurrent(started)) return;
    state.departments = deps; state.subdivisions = subs;
  } catch { /* справочник недоступен — редактор сотрудника обойдётся кешем */ }
  try {
    const kd = await api('/api/docs/kinds', { silent: true });
    if (!authContextIsCurrent(started)) return;
    state.docKinds = kd.kinds || []; state.docPlaceholders = kd.placeholders || {};
  } catch { /* Оставляем ранее загруженные шаблоны. */ }
  /* Коды Табеля нужны редактору смены: «код в табеле» — выбор из справочника,
     а не свободный текст (T1). Недоступен — редактор покажет текущее значение. */
  try {
    const tc = await api('/api/shift-types/tabel-codes', { silent: true });
    if (!authContextIsCurrent(started)) return;
    state.tabelCodes = tc.codes || [];
  } catch { /* Оставляем ранее загруженные коды. */ }
}

/* ══════════════════════════════════════════════════════════════════
   ГРАФИК: блоки смен, цвета должностей, произвольные циклы
   ══════════════════════════════════════════════════════════════════ */
/* Разделы «Отметки» (доска), «Факт» (история сессий), «Табель», «Управленческий табель»,
   «Права доступа» и «Журнал аудита» — по файлу на экран: modules/marks.js, fact.js,
   tabel.js, mgmt.js, access.js, audit.js (движок v7.1). */



/* ══════════════════════════════════════════════════════════════════
   СТАРТ
   ══════════════════════════════════════════════════════════════════ */
/* Форма логина отправляется НАТИВНО (action=/api/auth/login-form, 303-редирект):
   связку «submit формы с паролем → редирект» менеджеры паролей распознают без
   эвристик и предлагают сохранить пароль сразу после входа. Ошибки возвращаются
   кодом в ?login_error=… и показываются здесь при старте. */
const LOGIN_ERRORS = {
  invite: "Запросите приглашение у администратора для подключения устройства.",
  auth: 'Неверный логин или пароль',
  rate: 'Слишком много неудачных попыток входа. Подождите несколько минут.',
  disabled: 'Учётная запись отключена',
};

// Нативный вход завершается редиректом. Отличаем его от обычного открытия новой вкладки.
const loginSubmitted = 'butler.login-submitted';
const taskLinkOnLogin = 'butler.task-link';
const settingsLinkOnLogin = 'butler.settings-link';

function parseTaskId(value) {
  if (!/^[1-9][0-9]*$/.test(value || '')) return null;
  const id = Number(value);
  return Number.isSafeInteger(id) ? id : null;
}

function takeTaskLink() {
  const url = new URL(location.href);
  const direct = url.searchParams.get('task');
  let remembered;
  try {
    remembered = sessionStorage.getItem(taskLinkOnLogin);
    sessionStorage.removeItem(taskLinkOnLogin);
  } catch { /* прямая ссылка остаётся доступна */ }
  if (url.searchParams.has('task')) {
    url.searchParams.delete('task');
    history.replaceState(history.state, '', url);
  }
  return parseTaskId(direct ?? remembered);
}

function restoreSettingsLink() {
  try {
    const hash = sessionStorage.getItem(settingsLinkOnLogin);
    sessionStorage.removeItem(settingsLinkOnLogin);
    if (!location.hash && settingsHash.test(hash || '')) history.replaceState(history.state, '', hash);
  } catch { /* настройки открываются из меню */ }
}

$('#login-form').addEventListener('submit', event => {
  if (!validatePasswords(event.currentTarget)) return event.preventDefault();
  try {
    sessionStorage.setItem(loginSubmitted, '1');
    const taskId = parseTaskId(new URLSearchParams(location.search).get('task'));
    if (taskId) sessionStorage.setItem(taskLinkOnLogin, String(taskId));
    if (settingsHash.test(location.hash)) sessionStorage.setItem(settingsLinkOnLogin, location.hash);
  } catch { /* /me всё равно привяжет вкладку */ }
});

$('#logout-btn').onclick = async () => {
  const started = authContextSnapshot();
  if (!authContextIsCurrent(started)) return;
  try { await api('/api/auth/logout', { method: 'POST', silent: true }); }
  catch { await expireAuthContext(started); }
};
$('#change-pass-btn').onclick = () => openModal({
  title: 'Смена пароля',
  subtitle: 'Потребуется старый пароль для подтверждения',
  body: html`
    <label class="field"><span>Старый пароль</span><input type="password" id="cp-old" autocomplete="current-password" name="old_password" aria-describedby="cp-old-layout"><small class="form-error" id="cp-old-layout" role="alert" hidden></small></label>
    <label class="field"><span>Новый пароль</span><input type="password" id="cp-new" autocomplete="new-password" name="new_password" aria-describedby="cp-new-layout"><small class="form-error" id="cp-new-layout" role="alert" hidden></small></label>
    <label class="field"><span>Подтверждение нового пароля</span><input type="password" id="cp-new2" autocomplete="new-password" name="password_confirmation" aria-describedby="cp-new2-layout"><small class="form-error" id="cp-new2-layout" role="alert" hidden></small></label>`,
  footer: html`<button class="btn btn-ghost" data-cancel>Отмена</button>
           <button class="btn btn-primary" data-save>Сменить пароль</button>`,
  onMount(m) {
    m.querySelector('[data-cancel]').onclick = closeModal;
    m.querySelector('[data-save]').onclick = async () => {
      if (!validatePasswords(m)) return;
      const nw = $('#cp-new').value, nw2 = $('#cp-new2').value;
      if (!$('#cp-old').value) return toast('Введите старый пароль', 'warn');
      if (!nw) return toast('Введите новый пароль', 'warn');
      if (nw !== nw2) return toast('Новый пароль и подтверждение не совпадают', 'warn');
      const view = state.view;
      try {
        const res = await api('/api/auth/change-password', { method: 'POST',
          body: { old_password: $('#cp-old').value, new_password: nw } });
        const started = authContextSnapshot();
        if (started.context !== res.auth_context || !authContextIsCurrent(started)) return;
        closeModal();
        if (state.user) navigate(view);
        else {
          // Foreground validation may have cleared the shell while the issuer body was in flight.
          try {
            const me = await api('/api/auth/me');
            if (!authContextIsCurrent(started) || me.auth_context !== started.context) {
              await expireAuthContext(started);
              return;
            }
            state.user = me.user;
            await enterApp(me, view);
          } catch { await expireAuthContext(started); return; }
        }
        toast('Пароль изменён', 'ok');
      } catch (e) { toast(e.message, 'err'); }
    };
  },
});
$('#stop-impersonation').onclick = async () => {
  const r = await api('/api/auth/impersonate/stop', { method: 'POST' });
  if (await switchImpersonation(r, startView())) toast('Вы вернулись в свой интерфейс', 'ok');
};

export async function switchImpersonation(session, view) {
  if (getCookie('tt_auth_context') !== session.auth_context) return false;
  deactivateShell();
  const started = authContextSnapshot();
  $('#user-name').textContent = session.user.name;
  try {
    const me = await api('/api/auth/me');
    if (!authContextIsCurrent(started)) return false;
    if (me.auth_context === session.auth_context) {
      resetUserCalendar(me.server_time_local);
      state.user = me.user;
      applyMe(me);
      sidebarCompact = readSidebarPreference();
      renderUserChip();
      $('#app').classList.remove('hidden');
      navigate(view);
      return true;
    }
  } catch { /* при 401 уже показан вход; при потере связи заново загрузим оболочку */ }
  if (authContextSnapshot().context === session.auth_context) location.reload();
  return false;
}


if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost'
    || location.hostname === '127.0.0.1')) {
  navigator.serviceWorker.register('/sw.js').then(reg => {
    reg.addEventListener('updatefound', () => {
      const nw = reg.installing;
      nw?.addEventListener('statechange', () => {
        if (nw.state === 'installed' && navigator.serviceWorker.controller) {
          toast('Доступна новая версия приложения — обновите страницу', 'ok');
        }
      });
    });
  }).catch(e => console.warn('SW:', e));
}

export async function bootApp() {
  const initial = authContextSnapshot();
  let fromLogin = false;
  try {
    fromLogin = sessionStorage.getItem(loginSubmitted) === '1';
    sessionStorage.removeItem(loginSubmitted);
  } catch { /* хранилище может быть отключено */ }
  api('/api/health', { silent: true, allow401: true })
    .then(h => {
      if (!state.user) syncServerClock(h?.server_time_local);
      state.appTz = h?.tz || '';
    }).catch(() => {});
  const loginErr = new URLSearchParams(location.search).get('login_error');
  if (loginErr) history.replaceState(null, '', location.pathname + location.hash);
  if (!loginErr) {
    const step = await api("/api/auth/factor/status", { silent: true, allow401: true }).catch(() => null);
    if (step?.next) {
      showLogin();
      await showFactor(step.next);
      return;
    }
  }
  try {
    const me = await api('/api/auth/me', { silent: true, allow401: true });
    if (authContextSnapshot().eventId !== initial.eventId) return;
    if (me?.user) {
      const marker = getCookie('tt_auth_context');
      if (marker && marker !== me.auth_context) {
        adoptAuthContext(me.auth_context);
        await expireAuthContext(authContextSnapshot());
        return;
      }
      if (fromLogin) publishAuthContext(me.auth_context);
      else adoptAuthContext(me.auth_context);
      const started = authContextSnapshot();
      await loadMediaLimits();     // лимиты фото/видео для подсказок загрузки
      if (!authContextIsCurrent(started) || started.context !== me.auth_context) {
        await expireAuthContext(started);
        return;
      }
      state.user = me.user;
      if (fromLogin) restoreSettingsLink();
      await enterApp(me);
      return;
    }
  } catch { /* не авторизован */ }
  showLogin();
  if (loginErr) {
    const box = $('#login-error');
    box.textContent = LOGIN_ERRORS[loginErr] || 'Не удалось войти';
    box.classList.remove('hidden');
  }
}
/* Точка входа для сквозных тестов (Playwright) и отладки в консоли браузера: остальные имена модулей
   снаружи не видны. Код интерфейса этими свойствами не пользуется. */
Object.assign(window, { navigate, state, toast, openModal });
/* Точка входа для сквозных тестов (Playwright) и отладки в консоли браузера: остальные имена модулей
   снаружи не видны. Код интерфейса этими свойствами не пользуется. */
Object.assign(window, { navigate, state, toast, openModal });
paletteInit({ menu: visibleTabs, navigate });
paletteBoot();
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && (e.code === 'KeyK' || String(e.key).toLowerCase() === 'k')) {
    e.preventDefault();
    togglePalette();
  }
});

/* Обработчики очистки разделов известны до подключения событий сессии.
   Повторный вход вызывает bootApp без повторной установки подписок. */
export function startApp(reset, loadTasks) {
  resetScreens = reset;
  loadTaskActions = loadTasks;
  subscribeAuthContext(event => { if (event.external && event.context) deactivateShell(); });
  subscribeSessionRejection(deactivateShell);
  initRecovery();
  setLoginHandler(showLogin);
  return bootApp();
}

function clearFactor() {
  $('#factor-key').textContent = '';
  $('#factor-codes').textContent = '';
  $('#factor-error').textContent = '';
  $('#factor-code').value = '';
  $('#factor-qr').removeAttribute('src');
  $('#factor-form').classList.add('hidden');
  $('#factor-complete').classList.add('hidden');
}

async function showFactor(step) {
  clearFactor();
  $('#security-entry').classList.add('hidden');
  $('#login-form').classList.add('hidden');
  const form = $('#factor-form');
  form.dataset.step = step;
  form.classList.remove('hidden');
  $('#factor-setup').classList.toggle('hidden', step !== 'setup');
  $('#factor-backup').classList.toggle('hidden', step !== 'verify');
  const field = $('#factor-code');
  const password = step === 'change_password';
  field.name = password ? 'new_password' : 'code';
  field.type = password ? 'password' : 'text';
  $("#factor-code-layout").hidden = true;
  field.removeAttribute("aria-invalid");
  field.autocomplete = password ? 'new-password' : 'one-time-code';
  field.inputMode = ['verify', 'setup'].includes(step) ? 'numeric' : 'text';
  $('#factor-label').textContent = {
    activate: 'Код подключения из терминала', verify: 'Одноразовый код',
    setup: 'Первый код с устройства', change_password: 'Срок пароля истёк. Введите новый пароль',
    backup: 'Резервный код администратора',
  }[step];
  field.focus();
  if (step === 'setup') {
    try {
      const result = await api('/api/auth/factor/setup', { method: 'POST', allow401: true });
      if (form.classList.contains('hidden') || form.dataset.step !== step) return;
      $('#factor-qr').src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(result.qr_svg);
      $('#factor-key').textContent = result.manual_key;
    } catch (e) { $('#factor-error').textContent = e.message; }
  }
}

window.addEventListener('pagehide', clearFactor);
$('#factor-cancel').addEventListener('click', showLogin);
$('#factor-login').addEventListener('click', showLogin);
$('#factor-backup').addEventListener('click', () => showFactor('backup'));
$('#factor-form').addEventListener('submit', async e => {
  e.preventDefault();
  const form = e.currentTarget;
  const step = form.dataset.step;
  const field = $('#factor-code');
  if (step === "change_password" && !validatePasswords(form)) return;
  const body = { [field.name]: field.value };
  field.value = '';
  const paths = {
    activate: '/api/auth/factor/activate', verify: '/api/auth/factor/verify',
    setup: '/api/auth/factor/confirm', change_password: '/api/auth/factor/password',
    backup: '/api/auth/factor/backup',
  };
  const submit = form.querySelector('[type=submit]');
  submit.disabled = true;
  try {
    const result = await api(paths[step], { method: 'POST', body, allow401: true });
    clearFactor();
    if (result.auth_context) {
      publishAuthContext(result.auth_context);
      restoreSettingsLink();
      await bootApp();
    } else if (result.next === 'choose_session') {
      window.dispatchEvent(new CustomEvent('security-replace', { detail: result }));
    } else if (result.next === 'login') {
      $('#factor-complete').classList.remove('hidden');
      $('#factor-message').textContent = result.backup_codes
        ? 'Сохраните резервные коды отдельно от телефона. Они показываются один раз. Для входа дождитесь нового кода.'
        : 'Настройка завершена. Войдите заново с новым одноразовым кодом.';
      $('#factor-codes').textContent = (result.backup_codes || []).join('\n');
    } else await showFactor(result.next);
  } catch (err) {
    $('#factor-error').textContent = err.message;
    field.focus();
  } finally { submit.disabled = false; }
});
