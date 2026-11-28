/* У браузера одна подписка для всего приложения. Привязка принадлежит сессии,
   поэтому после смены пользователя она никогда не отправляется серверу сама. */
import { api, authContextIsCurrent, authContextSnapshot, state } from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';

const CONFIG = '/api/task-push/config';
const SUBSCRIPTION = '/api/task-push/subscription';
const BINDING_KEY = 'butler.task-push.v1';
const UNAVAILABLE = 'Уведомления о задачах недоступны.';
let mountedSession;

function readBinding(auth) {
  try {
    const saved = JSON.parse(localStorage.getItem(BINDING_KEY));
    if (auth.context && saved?.context === auth.context && typeof saved.endpoint === 'string'
        && typeof saved.active === 'boolean') return saved;
  } catch { /* Сохранённая привязка недоступна. */ }
  return null;
}

function applicationKey(value) {
  if (typeof value !== 'string') return null;
  try {
    const base64 = value.replace(/-/g, '+').replace(/_/g, '/');
    const bytes = Uint8Array.from(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')), char => char.charCodeAt(0));
    return bytes.length === 65 && bytes[0] === 4 ? bytes : null;
  } catch { return null; }
}

async function readyRegistration() {
  let timer;
  try {
    return await Promise.race([navigator.serviceWorker.ready, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('Нет активного приложения')), 10000);
    })]);
  } finally { clearTimeout(timer); }
}

function current(view) {
  return state.user === view.user && !view.user?.impersonated && view.user?.employee_id != null
    && authContextIsCurrent(view.auth);
}

function draw(view) {
  const active = view.binding?.active;
  const disabled = !active && (!view.key || Notification.permission === 'denied');
  for (const host of view.hosts) {
    if (!host.isConnected) { view.hosts.delete(host); continue; }
    render(html`<div class="sb-line">
      <button type="button" class="btn btn-sm" ?disabled=${disabled}
        aria-disabled=${view.busy ? 'true' : nothing}
        @click=${() => active ? disable(view) : enable(view)}>${active
          ? 'Отключить уведомления о задачах' : 'Включить уведомления о задачах'}</button>
      ${view.binding && !active ? html`<button type="button" class="btn btn-sm btn-ghost"
        aria-disabled=${view.busy ? 'true' : nothing} @click=${() => disable(view)}>Отключить уведомления о задачах</button>` : nothing}
      <span class="muted" role="status">${view.message}</span>
    </div>`, mount(host));
  }
}

async function load(view) {
  const eligible = current(view);
  if (!eligible || !window.isSecureContext || !('serviceWorker' in navigator)
      || !('Notification' in window) || !('PushManager' in window)) {
    if (!eligible) view.binding = null;
    view.message = UNAVAILABLE;
    draw(view);
    return;
  }
  try {
    const config = await api(CONFIG, { silent: true });
    if (!current(view)) return;
    const key = config.enabled ? applicationKey(config.public_key) : null;
    if (key) {
      const registration = await readyRegistration();
      if (!current(view)) return;
      if (registration.pushManager) {
        view.registration = registration;
        view.key = key;
        view.publicKey = config.public_key;
        const binding = view.binding;
        if (binding?.active) {
          const existing = await registration.pushManager.getSubscription();
          if (!current(view)) return;
          if (binding === view.binding
              && (existing?.endpoint !== binding.endpoint || binding.publicKey !== view.publicKey)) {
            view.binding = { ...binding, active: false };
          }
        }
      }
    }
    if (!view.key) view.message = UNAVAILABLE;
    else if (view.binding?.active) view.message = 'Уведомления о задачах включены в этой сессии.';
    else if (Notification.permission === 'denied') view.message = 'Разрешите уведомления в настройках браузера.';
    else view.message = view.binding ? 'Подключите уведомления заново.' : '';
  } catch {
    if (current(view)) view.message = UNAVAILABLE;
  }
  if (current(view)) draw(view);
}

async function enable(view) {
  if (!current(view) || view.busy || !view.key || Notification.permission === 'denied') return;
  view.busy = true;
  draw(view);
  try {
    // Запрос разрешения должен начаться до первого ожидания в обработчике нажатия.
    const permission = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
    if (!current(view)) return;
    if (permission !== 'granted') {
      view.message = permission === 'denied' ? 'Разрешите уведомления в настройках браузера.' : '';
      return;
    }
    const manager = view.registration.pushManager;
    let subscription = await manager.getSubscription();
    if (!current(view)) return;
    const binding = readBinding(view.auth) || view.binding;
    if (subscription && (subscription.endpoint !== binding?.endpoint || binding.publicKey !== view.publicKey)) {
      // Прежняя подписка может принадлежать другой сессии или использовать заменённый ключ.
      const removed = await subscription.unsubscribe();
      if (!current(view)) return;
      if (!removed && await manager.getSubscription()) throw new Error('Не удалось убрать прежнюю подписку');
      if (!current(view)) return;
      subscription = null;
    }
    if (!subscription) subscription = await manager.subscribe({ userVisibleOnly: true, applicationServerKey: view.key });
    if (!current(view)) return;
    const { endpoint, keys } = subscription.toJSON();
    const pending = { context: view.auth.context, endpoint, publicKey: view.publicKey, active: false };
    // Адрес нужен и при потерянном ответе PUT, чтобы пользователь мог отозвать подписку.
    localStorage.setItem(BINDING_KEY, JSON.stringify(pending));
    view.binding = pending;
    await api(SUBSCRIPTION, { method: 'PUT', body: { endpoint, keys }, silent: true });
    if (!current(view)) return;
    view.binding = { ...pending, active: true };
    localStorage.setItem(BINDING_KEY, JSON.stringify(view.binding));
    view.message = 'Уведомления о задачах включены в этой сессии.';
  } catch {
    if (current(view)) view.message = 'Не удалось включить уведомления. Попробуйте ещё раз.';
  } finally {
    view.busy = false;
    if (current(view)) draw(view);
  }
}

async function disable(view) {
  if (!current(view) || view.busy || !view.binding) return;
  const { endpoint } = view.binding;
  view.busy = true;
  draw(view);
  try {
    await api(SUBSCRIPTION, { method: 'DELETE', body: { endpoint }, silent: true });
    if (!current(view)) return;
    view.binding = null;
    view.message = 'Уведомления о задачах отключены.';
    try {
      if (readBinding(view.auth)?.endpoint === endpoint) localStorage.removeItem(BINDING_KEY);
      const registration = view.registration || await navigator.serviceWorker.getRegistration();
      const subscription = await registration?.pushManager?.getSubscription();
      if (current(view) && subscription?.endpoint === endpoint) await subscription.unsubscribe();
    } catch { /* Сервер уже прекратил доставку. */ }
  } catch {
    if (current(view)) view.message = 'Не удалось отключить уведомления. Попробуйте ещё раз.';
  } finally {
    view.busy = false;
    if (current(view)) draw(view);
  }
}

export function mountTaskPush(host) {
  if (!host) return;
  const auth = authContextSnapshot();
  if (!mountedSession || mountedSession.user !== state.user
      || mountedSession.auth.context !== auth.context || mountedSession.auth.eventId !== auth.eventId) {
    const view = { auth, user: state.user, hosts: new Set([host]), binding: readBinding(auth),
      message: 'Проверяем доступность уведомлений…', busy: false, key: null, publicKey: null, registration: null };
    mountedSession = view;
    draw(view);
    void load(view);
    return;
  }
  mountedSession.hosts.add(host);
  draw(mountedSession);
}
