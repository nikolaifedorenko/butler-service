import { validatePasswords } from '../passwords.js';
import { $, api, closeModal, openModal, state, toast } from '../core.js';
import { html, nothing, render } from '../ui/html.js';

const codeField = length => html`<label class="field"><span>Одноразовый код</span>
  <input required name="code" inputmode="numeric" maxlength=${length} minlength=${length}
    pattern="[0-9]+" autocomplete="one-time-code"></label>`;
const submit = title => html`<button type="submit" class="btn btn-primary">${title}</button>`;
const action = (title, handler) => html`<button type="button" class="btn" @click=${handler}>${title}</button>`;

function handle(run) {
  return async event => {
    event.preventDefault();
    const form = event.currentTarget;
    if (form.tagName === 'FORM' && !validatePasswords(form)) return;
    const trigger = event.submitter || form;
    if (trigger.disabled) return;
    trigger.disabled = true;
    try {
      await run(form.tagName === 'FORM' ? Object.fromEntries(new FormData(form)) : {});
    } catch (error) {
      toast(error.message, 'err');
    } finally {
      trigger.disabled = false;
    }
  };
}

function entry(mode, token = '') {
  const request = mode === 'request';
  const invite = mode === 'invite';
  const email = mode === 'email';
  const host = $('#security-entry');
  const finish = handle(async data => {
    if (request) {
      await api('/api/auth/recovery/request', { method: 'POST', allow401: true, body: data });
      toast('Обратитесь к администратору для проверки личности', 'ok');
      return entry('menu');
    }
    if (email) {
      await api('/api/auth/contacts/verify-email', { method: 'POST', allow401: true, body: { token } });
      toast('Почта подтверждена. Сообщите администратору', 'ok');
      return entry('menu');
    }
    if (!data.password) delete data.password;
    if (invite) await api('/api/auth/invitations/activate', { method: 'POST', allow401: true, body: data });
    else await api('/api/auth/recovery/complete', { method: 'POST', allow401: true, body: data });
    location.reload();
  });
  if (mode === 'menu') {
    render(html`<div class="actions">
      ${action('Активировать приглашение', () => entry('invite'))}
      ${action('Забыли пароль или потеряли устройство?', () => entry('request'))}
      ${action('Ввести разрешение на восстановление', () => entry('recover'))}
    </div>`, host);
    return;
  }
  render(html`<form @submit=${finish}>
    <h3>${invite ? 'Активация' : email ? 'Подтверждение почты' : 'Восстановление доступа'}</h3>
    ${request ? html`<label class="field"><span>Логин</span>
      <input name="username" autocomplete="username" maxlength="64" required></label>`
      : email ? nothing : html`<label class="field"><span>Одноразовое разрешение</span>
      <input name="token" autocomplete="off" .value=${token} required></label>
      ${invite ? html`${action('Получить код', handle(async () => {
        await api('/api/auth/invitations/send-code', { method: 'POST', allow401: true, body: { token: $('input[name=token]', host).value } });
        toast('Проверьте личный чат Telegram', 'ok');
      }))}${codeField(8)}` : nothing}
      <label class="field"><span>Новый пароль</span><input id="recovery-password" name="password" type="password"
        autocomplete="new-password" aria-describedby="recovery-password-layout">
        <small class="form-error" id="recovery-password-layout" role="alert" hidden></small></label>
      <p class="hint">${invite ? 'Оставьте пустым, если пароль уже установлен.' : 'При замене только устройства оставьте поле пустым.'}</p>`}
    ${submit(request ? 'Оставить запрос' : 'Подтвердить')}
    ${action('Отмена', () => entry('menu'))}
  </form>`, host);
}

function sessionRows(rows, choose) {
  return rows.map(row => html`<div class="kv">
    <div><strong>${row.current ? 'Этот сеанс' : row.impersonated ? 'Как сотрудник' : 'Сеанс'}</strong>
      <div>Вход ${new Date(row.created_at).toLocaleString('ru')}</div>
      <div>Активность ${new Date(row.last_activity_at).toLocaleString('ru')}</div></div>
    ${action(choose ? 'Заменить' : 'Завершить', handle(async () => {
      if (choose) {
        let result;
        try {
          result = await api('/api/auth/sessions/replace', {
            method: 'POST', allow401: true, body: { session_id: row.id },
          });
        } catch (error) {
          if (error.statusCode !== 409) throw error;
          render(html`<p role="alert">Выбор сеанса устарел. Повторите вход.</p>
            ${returnToLogin()}`, $('#security-entry'));
          return;
        }
        if (result.next === 'choose_session') return chooseSession(result.sessions, true);
      } else await api(`/api/auth/sessions/${row.id}`, { method: 'DELETE' });
      if (choose || row.current) location.reload();
      else await showSessions();
    }))}
  </div>`);
}

export async function showSessions() {
  try {
    const rows = await api('/api/auth/sessions');
    openModal({ title: 'Активные сеансы', body: html`${sessionRows(rows, false)}`,
      footer: action('Завершить остальные', handle(async () => {
        await api('/api/auth/sessions/revoke-others', { method: 'POST', allow401: true, body: {} });
        await showSessions();
      })) });
  } catch (error) { toast(error.message, 'err'); }
}

function returnToLogin() {
  return action('Вернуться ко входу', () => location.reload());
}

function chooseSession(rows, repeat) {
  const host = $('#security-entry');
  host.classList.remove('hidden');
  render(html`<h3>Достигнут лимит устройств. Выберите сеанс для замены</h3>
    <p role="status">${repeat ? 'Сеанс завершён. Для входа завершите ещё один.' :
      'При снижении лимита может понадобиться несколько подтверждений.'}</p>
    ${sessionRows(rows, true)}${returnToLogin()}`, host);
}

export function initRecovery() {
  const pending = globalThis.takeSecurityLink();
  entry(pending?.mode || 'menu', pending?.token);
  window.addEventListener('security-replace', event => chooseSession(event.detail.sessions, false));
  let last = 0;
  const activity = event => {
    if (!event.isTrusted || !state.user || state.user.impersonated || Date.now() - last < 15000) return;
    last = Date.now();
    void api('/api/auth/sessions/activity', { method: 'POST', silent: true }).catch(() => {});
  };
  for (const name of ['pointerdown', 'keydown', 'wheel']) window.addEventListener(name, activity, { passive: true });
}

const identity = html`<label class="field"><input type="checkbox" name="identity" required> Личность проверена</label>`;
const inPerson = html`<label class="field"><input type="checkbox" name="personal"> Передать лично</label>`;

function issued(result) {
  if (result.token || result.start) {
    openModal({ title: 'Передайте лично. Повторный показ невозможен',
      body: html`<p><code style="overflow-wrap:anywhere">${result.token || result.start}</code></p>
        ${result.code ? html`<p>Код на 15 минут <code>${result.code}</code></p>` : nothing}` });
  } else {
    closeModal();
    toast('Сообщение отправлено', 'ok');
  }
}

function approveContact(employee_id, channel) {
  return handle(async () => {
    const contact = await api(`/api/auth/contacts/${employee_id}/${channel}`);
    const approve = handle(async ({ code }) => {
      await api('/api/auth/contacts/approve', { method: 'POST', allow401: true, body: { employee_id, channel, version: contact.version, code, identity_checked: true } });
      closeModal();
      toast('Контакт утверждён', 'ok');
    });
    openModal({ title: 'Сверьте личность и контакт', body: html`<form @submit=${approve}>
      <p>${contact.value} · версия ${contact.version}</p>
      ${identity}${codeField(6)}${submit('Утвердить')}</form>` });
  });
}

function recoveryDialog(employee_id, first = null) {
  const approve = handle(async data => {
    const operation = first || { employee_id, personal: !!data.personal, purpose: data.purpose };
    const result = await api('/api/auth/recovery/approve', { method: 'POST', allow401: true, body: { ...operation, code: data.code, identity_checked: true,
      ...(first ? { decision: 'finish', second_identity_checked: true } : {}) } });
    if (result.repeat) recoveryDialog(employee_id, operation);
    else issued(result);
  });
  openModal({ title: first ? 'Повторная проверка личности' : 'Восстановление доступа',
    body: html`<form @submit=${approve}>
      ${first ? html`<p>Проверьте личность для замены устройства и дождитесь нового кода администратора.</p>`
        : html`<label class="field">Что утрачено<select name="purpose">
            <option value="password">Пароль</option><option value="device">Устройство</option>
            <option value="both">Пароль и устройство</option></select></label>${inPerson}`}
      ${identity}${codeField(6)}${submit(first ? 'Завершить проверку' : 'Подтвердить')}</form>` });
}

export function employeeAccess(employee_id, invite) {
  const send = handle(async data => {
    if (data.personal && !data.identity) throw new Error('Проверьте личность для очной выдачи');
    issued(await api('/api/auth/invitations', { method: 'POST', allow401: true, body: { employee_id, personal: !!data.personal, identity_checked: !!data.identity } }));
  });
  openModal({ title: 'Доступ сотрудника', body: html`
    ${invite ? html`<form @submit=${send}>
      <h3>Приглашение</h3>${inPerson}
      <label class="field"><input type="checkbox" name="identity"> Личность проверена при встрече</label>
      ${submit('Выдать приглашение')}
      ${action('Отозвать', handle(async () => {
        await api('/api/auth/invitations/revoke', { method: 'POST', allow401: true, body: { employee_id } });
        closeModal();
        toast('Приглашение отозвано', 'ok');
      }))}</form>` : nothing}
    ${state.user.role === 'admin' ? html`
      <h3>Подтверждение контактов</h3>
      <p class="hint">Новая заявка заменит прежний контакт и отменит выданные разрешения.</p>
      <form @submit=${handle(async ({ email }) => issued(await api('/api/auth/contacts/request', { method: 'POST', allow401: true, body: { employee_id, channel: 'email', email } })))}>
        <label class="field">Рабочая почта<input type="email" name="email" autocomplete="off" required></label>
        ${submit('Отправить письмо')}${action('Утвердить почту', approveContact(employee_id, 'email'))}</form>
      ${action('Привязать Telegram', handle(async () => issued(await api('/api/auth/contacts/request', { method: 'POST', allow401: true, body: { employee_id, channel: 'telegram' } }))))}
      ${action('Утвердить Telegram', approveContact(employee_id, 'telegram'))}
      <hr>${action('Восстановить доступ', () => recoveryDialog(employee_id))}` : nothing}` });
}

export const configureLimits = handle(async () => {
  const data = await api('/api/auth/limits');
  const labels = {
    hours: 'Срок сеанса, ч', idle_minutes: 'Простой, мин', devices: 'Устройства',
    pair_attempts: 'Ошибки пароля с адреса для логина', ip_attempts: 'Ошибки пароля с адреса', code_attempts: 'Ошибки кода',
  };
  const save = handle(async values => {
    const body = Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value ? Number(value) : null]));
    await api('/api/auth/limits', { method: 'PUT', body });
    closeModal();
    toast('Ограничения сохранены', 'ok');
  });
  openModal({ title: 'Ограничения доступа', body: html`<form @submit=${save}>
    <p>Для отключения ограничения простоя или числа устройств оставьте поле пустым. Попытки считаются за 5 минут.</p>
    ${Object.entries(labels).map(([key, label]) => html`<label class="field">${label}
      <input type="number" min="1" name=${key} .value=${data[key] ?? ''} ?required=${!['devices', 'idle_minutes'].includes(key)}></label>`)}
    ${submit('Сохранить')}</form>` });
});
