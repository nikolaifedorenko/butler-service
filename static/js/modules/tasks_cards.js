import { can } from '../app.js';
import {
  $, api, authContextIsCurrent, authContextSnapshot, closeDrawer, closeModal,
  dateRu, hhmm, openDrawer, openModal, toast,
} from '../core.js';
import { dataState } from '../ui/data_state.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { openReservationCard } from './stays_card.js';
import { openGuestCard } from './stays_forms.js';

export const taskStatuses = {
  todo: { label: 'Новая', tone: 'muted' },
  in_progress: { label: 'В работе', tone: 'info' },
  done: { label: 'Выполнена', tone: 'ok' },
};
const sourceLabels = { guest: 'Гость', reservation: 'Бронь', event: 'Событие гостя' };
const historyLabels = { created: 'Задача создана', assigned: 'Исполнитель изменён', status: 'Статус изменён', comment: 'Комментарий' };
const deadlineText = due => [dateRu(due?.slice(0, 10)), hhmm(due)].filter(Boolean).join(' · ');

export function taskStatus(status) {
  const { label, tone } = taskStatuses[status];
  return html`<span class=${'badge ' + tone}>${label}</span>`;
}

export function taskDeadline(task) {
  return html`<span class=${task.overdue ? 'task-overdue' : 'muted'}>${deadlineText(task.due_at)}${task.overdue ? ' · просрочено' : ''}</span>`;
}

function sourceField(source) {
  if (source?.kind === 'guest' && source.guest_id) return { kind: 'guest', guest_id: source.guest_id };
  if (source?.kind === 'reservation' && source.reservation_id) {
    return { kind: 'reservation', reservation_id: source.reservation_id };
  }
  if (source?.kind === 'event' && source.guest_id && source.event_date) {
    return { kind: 'event', guest_id: source.guest_id, event_date: source.event_date };
  }
  return null;
}

const assigneeOptions = rows => rows.map(person => html`<option value=${person.id}>${person.name}</option>`);

export function openTaskForm({ source = null, onSaved, returnFocusTo } = {}) {
  if (!can('tasks.assign')) return;
  const auth = authContextSnapshot();
  const context = sourceField(source);
  const origin = returnFocusTo?.() || document.activeElement;
  const overDrawer = origin?.closest('#drawer') && !$('#drawer-backdrop').classList.contains('hidden');
  const show = overDrawer ? openModal : openDrawer;
  const close = overDrawer ? closeModal : closeDrawer;
  return show({
    title: 'Новая задача', returnFocusTo,
    body: html`<form id="task-create-form">
      <label class="field"><span>Название</span><input name="title" type="text" required maxlength="200"></label>
      <label class="field"><span>Исполнитель</span><select name="assignee" required disabled>
        <option value="">Загружаем исполнителей…</option>
      </select></label>
      <div data-task-assignee-state></div>
      <label class="field"><span>Срок</span><input name="due" type="datetime-local" required></label>
      <label class="field"><span>Описание</span><textarea name="description" rows="3" maxlength="4000"></textarea></label>
      ${context ? html`<div class="task-context"><span class="muted">Связь</span>
        <p>${source.label || sourceLabels[context.kind]}</p></div>` : nothing}
      <p class="task-form-error" data-task-form-error role="alert" hidden></p>
    </form>`,
    footer: html`<button type="button" class="btn btn-ghost" @click=${close}>Отмена</button>
      <button type="submit" form="task-create-form" class="btn btn-primary" data-task-create disabled>Создать задачу</button>`,
    onMount(dialog) {
      const form = $('#task-create-form', dialog);
      const select = $('[name=assignee]', form);
      const status = $('[data-task-assignee-state]', form);
      const submit = $('[data-task-create]', dialog);
      const problem = $('[data-task-form-error]', form);
      const current = () => form.isConnected && authContextIsCurrent(auth);
      let busy = false;

      function showError(message) {
        problem.textContent = message;
        problem.hidden = !message;
      }
      async function loadAssignees() {
        select.disabled = true;
        submit.disabled = true;
        try {
          const people = await api('/api/tasks/assignees', { silent: true });
          if (!current()) return;
          select.replaceChildren(new Option(people.length ? 'Выберите исполнителя' : 'Нет доступных исполнителей', ''),
            ...people.map(person => new Option(person.name, person.id)));
          render(nothing, status);
          select.disabled = submit.disabled = !people.length;
        } catch {
          if (!current()) return;
          select.replaceChildren(new Option('Исполнители не загрузились', ''));
          render(html`<button type="button" class="btn btn-sm" @click=${loadAssignees}>Повторить загрузку</button>`, status);
        }
      }
      form.onsubmit = async event => {
        event.preventDefault();
        if (busy || select.disabled || !current()) return;
        const values = new FormData(form);
        const title = values.get('title').trim();
        if (!title) {
          showError('Введите название задачи.');
          $('[name=title]', form).focus();
          return;
        }
        busy = submit.disabled = true;
        showError('');
        const description = values.get('description').trim();
        const body = { title, assignee_id: Number(values.get('assignee')), due_at: values.get('due') };
        if (description) body.description = description;
        if (context) body.source = context;
        try {
          const task = await api('/api/tasks', { method: 'POST', body, silent: true });
          if (!current()) return;
          close();
          toast('Задача создана', 'ok');
          onSaved?.(task);
        } catch (error) {
          if (current()) showError(error.message);
        } finally {
          if (current()) busy = submit.disabled = false;
        }
      };
      $('[name=title]', form).focus({ preventScroll: true });
      loadAssignees();
    },
  });
}

function sourceAction(source, open) {
  if (!source) return nothing;
  const guest = can('stays.guests') || can('stays.mine') || can('stays.mine_guest_edit');
  const linked = (source.kind === 'guest' && guest) || (source.kind === 'reservation' && can('stays.view'))
    || (source.kind === 'event' && (can('stays.guests') || can('stays.mine')));
  const label = source.kind === 'event' && source.event_date
    ? 'Событие · ' + dateRu(source.event_date)
    : source.label || sourceLabels[source.kind];
  return html`<div class="task-context"><span class="muted">Связь</span>
    ${linked ? html`<button type="button" class="btn btn-sm btn-ghost" data-task-source @click=${open}>${label}</button>`
      : html`<span>${label}</span>`}</div>`;
}

export function openTaskDetails(id, { returnFocusTo, onChanged } = {}) {
  if (!can('tasks.view') && !can('tasks.assign')) return;
  const auth = authContextSnapshot();
  return openDrawer({
    title: 'Задача', returnFocusTo,
    body: html`<div data-task-detail></div>`,
    onMount(dialog) {
      const host = $('[data-task-detail]', dialog);
      const current = () => host.isConnected && authContextIsCurrent(auth);
      let task = null;
      let errorMessage = '';
      let loadError = '';
      let busy = false;
      let comment = '';
      let assignees = null;
      let reassign = false;
      let assignee = '';
      let sourceRevision = 0;

      async function read() {
        if (!current()) return;
        try {
          const result = await api(`/api/tasks/${id}`, { silent: true });
          if (!current()) return;
          task = result;
          loadError = '';
          $('#drawer-title', dialog).textContent = task.title;
        } catch (error) {
          if (!current()) return;
          task = null;
          $('#drawer-title', dialog).textContent = 'Задача';
          loadError = error.statusCode === 403 || error.statusCode === 404 ? 'denied' : 'retry';
        }
        draw();
      }

      async function mutate(path, method, body) {
        if (busy || !current()) return;
        const previous = document.activeElement;
        busy = true;
        errorMessage = '';
        draw();
        try {
          const updated = await api(path, { method, body, silent: true });
          if (!current()) return;
          task = updated;
          if (method === 'POST') comment = '';
          if (body.assignee_id) reassign = false;
          onChanged?.(updated);
        } catch (error) {
          if (!current()) return;
          if (error.statusCode === 409) {
            await read();
            if (!current()) return;
            errorMessage = 'Задача изменилась. Карточка обновлена.';
          } else errorMessage = error.message;
        } finally {
          if (current()) {
            busy = false;
            const restore = document.activeElement === document.body || document.activeElement === previous;
            draw();
            if (restore) {
              const focus = previous?.isConnected && !previous.disabled ? previous : $('[data-task-detail-status]', host);
              focus?.focus({ preventScroll: true });
            }
          }
        }
      }

      const change = patch => mutate(`/api/tasks/${id}`, 'PATCH', { ...patch, revision: task.revision });
      async function startAssignment() {
        if (!current() || busy) return;
        reassign = true;
        assignee = '';
        errorMessage = '';
        draw();
        if (assignees === null) {
          try {
            assignees = await api('/api/tasks/assignees', { silent: true });
          } catch (error) {
            if (current()) {
              errorMessage = error.message;
              reassign = false;
              draw();
            }
            return;
          }
          if (!current() || !reassign) return;
          draw();
        }
        $('[data-task-assignee]', host)?.focus({ preventScroll: true });
      }

      function openSource() {
        const source = task.source;
        if (busy) return;
        if (source.kind !== 'reservation' && comment.trim()) {
          errorMessage = 'Сохраните комментарий или очистите поле перед переходом.';
          draw();
          $('.task-comment textarea', host)?.focus({ preventScroll: true });
          return;
        }
        const generation = ++sourceRevision;
        const trigger = () => $('[data-task-source]', host);
        const visible = () => current() && generation === sourceRevision;
        const canOpen = () => trigger()?.closest('[inert]') === null;
        const live = () => visible() && canOpen();
        const failed = () => { if (live()) toast('Связанная запись недоступна.', 'err'); };
        if (!live()) return;
        if (source.kind === 'event') {
          import('./guest_events.js').then(calendar => {
            if (!live()) return;
            if (typeof calendar.openGuestEventsAt !== 'function') throw new Error('Раздел недоступен');
            closeDrawer();
            calendar.openGuestEventsAt(source.event_date);
          }).catch(failed);
        } else if (source.kind === 'guest') {
          openGuestCard(source.guest_id, undefined, {
            isCurrent: () => authContextIsCurrent(auth), canOpen: live, returnFocusTo, silent: true,
          }).catch(failed);
        } else { // sourceAction создаёт кнопку только для события, гостя и брони.
          openReservationCard(source.reservation_id, undefined, {
            isCurrent: live, returnFocusTo: trigger, silent: true,
          }).catch(failed);
        }
      }

      function draw() {
        if (!task) {
          const message = loadError === 'denied' ? dataState('error', 'Задача недоступна.')
            : loadError === 'retry' ? dataState('error', 'Задача не загрузилась.',
              html`<button type="button" class="btn btn-sm" @click=${read}>Повторить</button>`)
            : dataState('loading', 'Загружаем задачу…');
          render(message, mount(host));
          return;
        }
        const showProgress = task.can_progress && task.status !== 'in_progress';
        const showComplete = task.can_progress && task.status !== 'done';
        const showReopen = task.can_progress && task.status !== 'todo';
        const candidates = assignees?.filter(person => person.id !== task.assignee.id) || [];
        render(html`<div class="task-detail">
          <div class="task-detail-status" tabindex="-1" data-task-detail-status>${taskStatus(task.status)} ${taskDeadline(task)}</div>
          <dl>
            <div><dt>Исполнитель</dt><dd>${task.assignee.name}</dd></div>
            <div><dt>Поставил задачу</dt><dd>${task.author.name}</dd></div>
          </dl>
          ${task.description ? html`<p class="task-description">${task.description}</p>` : nothing}
          ${sourceAction(task.source, openSource)}
          <div class="task-actions">
            ${showProgress ? html`<button type="button" class="btn btn-sm" ?disabled=${busy}
              @click=${() => change({ status: 'in_progress' })}>Взять в работу</button>` : nothing}
            ${showComplete ? html`<button type="button" class="btn btn-sm btn-primary" ?disabled=${busy}
              @click=${() => change({ status: 'done' })}>Выполнить</button>` : nothing}
            ${showReopen ? html`<button type="button" class="btn btn-sm btn-ghost" ?disabled=${busy}
              @click=${() => change({ status: 'todo' })}>Вернуть в новые</button>` : nothing}
            ${task.can_assign && !reassign ? html`<button type="button" class="btn btn-sm" ?disabled=${busy}
              @click=${startAssignment}>Переназначить</button>` : nothing}
          </div>
          ${task.can_assign && reassign ? html`<form class="task-reassign" @submit=${event => {
            event.preventDefault();
            if (assignee) change({ assignee_id: Number(assignee) });
          }}>
            <label class="field"><span>Новый исполнитель</span><select data-task-assignee required ?disabled=${busy || assignees === null}
              .value=${assignee} @change=${event => { assignee = event.currentTarget.value; draw(); }}>
              <option value="">${assignees === null ? 'Загрузка…' : candidates.length ? 'Выберите исполнителя' : 'Нет других исполнителей'}</option>
              ${assigneeOptions(candidates)}
            </select></label>
            <div class="task-actions"><button class="btn btn-sm btn-primary" ?disabled=${busy || !assignee}>Сохранить исполнителя</button>
              <button type="button" class="btn btn-sm btn-ghost" ?disabled=${busy} @click=${() => { reassign = false; draw(); }}>Отмена</button></div>
          </form>` : nothing}
          ${errorMessage ? html`<p class="task-form-error" role="alert">${errorMessage}</p>` : nothing}

          <section aria-label="История задачи">
            <h4>История</h4>
            <ol class="task-history">${(task.history || []).map(entry => html`<li>
              <div><strong>${entry.actor_name}</strong> <time datetime=${entry.at} class="muted">${deadlineText(entry.at)}</time></div>
              <p>${entry.text || historyLabels[entry.kind]}</p>
            </li>`)}</ol>
          </section>
          <form class="task-comment" @submit=${event => {
            event.preventDefault();
            const text = comment.trim();
            if (text) mutate(`/api/tasks/${id}/comments`, 'POST', { text });
            else {
              const field = event.currentTarget.querySelector('textarea');
              field.setCustomValidity('Введите комментарий.');
              field.reportValidity();
            }
          }}>
            <label class="field"><span>Комментарий</span><textarea rows="2" maxlength="4000" required ?disabled=${busy} .value=${comment}
              @input=${event => { event.currentTarget.setCustomValidity(''); comment = event.currentTarget.value; }}></textarea></label>
            <button class="btn btn-sm" ?disabled=${busy}>Отправить</button>
          </form>
        </div>`, mount(host));
      }
      draw();
      read();
    },
  });
}
