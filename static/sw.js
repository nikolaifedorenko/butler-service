/* Service Worker «Батлер Сервис».
   Статика (оболочка приложения) — из кэша, с фоновым обновлением; API — всегда сеть:
   отметки и табель никогда не берутся из кэша. Версию меняйте вместе с ?v= в index.html. */
const VERSION = 'tt-2026-12-21a';
// содержимое оболочки: 4c8bf92f0dd21ee5
const SHELL = [
  '/',
  '/static/css/app.css?v=2026-12-21a',
  '/static/css/base.css?v=2026-12-21a',
  '/static/css/components.css?v=2026-12-21a',
  '/static/css/tokens.css?v=2026-12-21a',
  '/static/js/app.js',
  '/static/js/bootstrap.js',
  '/static/js/core.js',
  '/static/js/modules/access.js',
  '/static/js/modules/audit.js',
  '/static/js/modules/cars.js',
  '/static/js/modules/cars_dict.js',
  '/static/js/modules/dicts.js',
  '/static/js/modules/docs.js',
  '/static/js/modules/employees.js',
  '/static/js/modules/engine_settings.js',
  '/static/js/modules/fact.js',
  '/static/js/modules/grafik.js',
  '/static/js/modules/guest_events.js',
  '/static/js/modules/marks.js',
  '/static/js/modules/me.js',
  '/static/js/modules/mgmt.js',
  '/static/js/modules/night.js',
  '/static/js/modules/night_dict.js',
  '/static/js/modules/punches_journal.js',
  '/static/js/modules/recovery.js',
  '/static/js/modules/settings.js',
  '/static/js/modules/settings_calc.js',
  '/static/js/modules/settings_calendar.js',
  '/static/js/modules/settings_codes.js',
  '/static/js/modules/settings_docs.js',
  '/static/js/modules/settings_groups.js',
  '/static/js/modules/settings_notify.js',
  '/static/js/modules/settings_overview.js',
  '/static/js/modules/settings_pay.js',
  '/static/js/modules/settings_security.js',
  '/static/js/modules/settings_shifts.js',
  '/static/js/modules/settings_system.js',
  '/static/js/modules/stays.js',
  '/static/js/modules/stays_blocks.js',
  '/static/js/modules/stays_board.js',
  '/static/js/modules/stays_bookings.js',
  '/static/js/modules/stays_card.js',
  '/static/js/modules/stays_edit_lease.js',
  '/static/js/modules/stays_family.js',
  '/static/js/modules/stays_family_canvas.js',
  '/static/js/modules/stays_family_layout.js',
  '/static/js/modules/stays_filters.js',
  '/static/js/modules/stays_forms.js',
  '/static/js/modules/stays_fund.js',
  '/static/js/modules/stays_fund_directories.js',
  '/static/js/modules/stays_fund_features.js',
  '/static/js/modules/stays_fund_import.js',
  '/static/js/modules/stays_fund_series.js',
  '/static/js/modules/stays_guests.js',
  '/static/js/modules/stays_mine.js',
  '/static/js/modules/stays_ooo.js',
  '/static/js/modules/stays_print.js',
  '/static/js/modules/stays_settings.js',
  '/static/js/modules/stays_state.js',
  '/static/js/modules/stays_values.js',
  '/static/js/modules/stays_views.js',
  '/static/js/modules/tabel.js',
  '/static/js/modules/task_context.js',
  '/static/js/modules/task_push.js',
  '/static/js/modules/tasks.js',
  '/static/js/modules/tasks_cards.js',
  '/static/js/modules/timesheet_common.js',
  '/static/js/modules/timesheet_layers.js',
  '/static/js/modules/today.js',
  '/static/js/passwords.js',
  '/static/js/print-page.js?v=2026-12-21a',
  '/static/js/registry.js',
  '/static/js/security-fragment.js?v=2026-12-21a',
  '/static/js/ui/data_state.js',
  '/static/js/ui/design_demo.js',
  '/static/js/ui/form.js',
  '/static/js/ui/guest_picker.js',
  '/static/js/ui/html.js',
  '/static/js/ui/palette.js',
  '/static/js/ui/period_nav.js',
  '/static/js/ui/theme.js?v=2026-12-21a',
  '/static/vendor/lit-html/directive.js',
  '/static/vendor/lit-html/lit-html.js',
  '/manifest.webmanifest',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname === '/sw.js') return;   // только сеть

  // навигация (index.html): сначала сеть — чтобы сразу получать новую версию; офлайн — из кэша
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(res => {
      // Страница ошибки прокси не должна заменять последнюю рабочую копию.
      if (res.ok) {
        const copy = res.clone();
        caches.open(VERSION).then(c => c.put('/', copy));
      }
      return res;
    }).catch(() => caches.match('/')));
    return;
  }

  // статика: из кэша, параллельно обновляем
  e.respondWith(caches.match(req).then(hit => {
    const net = fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(VERSION).then(c => c.put(req, copy)); }
      return res;
    }).catch(() => hit);
    return hit || net;
  }));
});

// Содержимое задачи загружает подписанный пользователь после открытия приложения.
function taskId(payload) {
  return payload && Object.keys(payload).length === 1 && Number.isSafeInteger(payload.task_id) && payload.task_id > 0
    ? payload.task_id : null;
}

self.addEventListener('push', event => {
  let id;
  try { id = taskId(event.data?.json()); } catch { return; }
  if (id === null) return;
  event.waitUntil(self.registration.showNotification('Новая задача', {
    icon: '/static/icons/icon-192.png', tag: 'task:' + id, data: { task_id: id },
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const id = taskId(event.notification.data);
  if (id === null) return;
  const url = new URL('/', self.registration.scope);
  url.searchParams.set('task', String(id));
  // Открытая вкладка может содержать несохранённую форму.
  event.waitUntil(self.clients.openWindow(url.href));
});
