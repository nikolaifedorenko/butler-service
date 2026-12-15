import { can, navigate } from '../app.js';
import { registerModule } from '../registry.js';
import { $, api, authContextIsCurrent, authContextSnapshot, loadGenerationFor, state, subscribeAuthContext } from '../core.js';
import { dataState } from '../ui/data_state.js';
import { mountTaskPush } from './task_push.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { openTaskDetails, openTaskForm, taskDeadline, taskStatus, taskStatuses } from './tasks_cards.js';

export { openTaskForm };
export const canAssignTasks = () => can('tasks.assign');

const blankFilters = () => ({ status: '', assignee: '', due: '' });
const taskDay = task => task.due_at.slice(0, 10);
async function readTasks(scope, { signal, activeOnly = false }) {
  const params = new URLSearchParams({ scope });
  if (activeOnly) params.set('active_only', 'true');
  const response = await api('/api/tasks?' + params, { silent: true, signal });
  if (!Array.isArray(response?.tasks) || typeof response.today !== 'string') throw new Error('Не удалось загрузить задачи.');
  return response;
}
const sortTasks = tasks => [...tasks].sort((a, b) => Number(a.status === 'done') - Number(b.status === 'done')
  || Number(b.overdue) - Number(a.overdue) || a.due_at.localeCompare(b.due_at) || a.id - b.id);
let requestedTask = null;
let showMine = false;

subscribeAuthContext(() => { requestedTask = null; showMine = false; });
registerModule({ views: { tasks: loadTasks } });

export function requestTask(id) {
  if (!Number.isSafeInteger(id) || id < 1 || !state.user || !(can('tasks.view') || canAssignTasks())) return false;
  requestedTask = { id, auth: authContextSnapshot() };
  return true;
}

function updateMine(tasks, update) {
  return tasks.filter(task => task.id !== update.id || task.assignee.id === update.assignee.id)
    .map(task => task.id === update.id ? update : task);
}

function openMine() {
  showMine = true;
  navigate('tasks');
}

const teamDueMatches = (task, due, today) => !due || (due === 'overdue' && task.overdue)
  || (due === 'today' && taskDay(task) === today) || (due === 'upcoming' && taskDay(task) > today);

function taskFilters(filters, assignees, team, update) {
  const active = Object.values(filters).some(Boolean);
  const field = (name, label, options) => html`<label class="field"><span>${label}</span>
    <select .value=${filters[name]} @change=${event => update({ [name]: event.currentTarget.value })}>
      ${options.map(([id, text]) => html`<option value=${id}>${text}</option>`)}
    </select></label>`;
  return html`<div class="task-filters">
    ${field('status', 'Статус', [['', 'Все статусы'], ...Object.entries(taskStatuses).map(([id, status]) => [id, status.label])])}
    ${team ? field('assignee', 'Исполнитель', [['', 'Все исполнители'], ...assignees.map(p => [p.id, p.name])]) : nothing}
    ${field('due', 'Срок', [['', 'Любой срок'], ['overdue', 'Просрочено'], ['today', 'Сегодня'], ['upcoming', 'Предстоящие']])}
    ${active ? html`<button type="button" class="btn btn-sm btn-ghost" @click=${() => update(blankFilters())}>Сбросить</button>` : nothing}
  </div>`;
}

function teamTaskRow(task, team, open) {
  return html`<li><button class="task-row" type="button" data-team-task=${task.id} aria-haspopup="dialog" @click=${open}>
    <span class="task-row-title">${task.title}</span>
    ${team ? html`<span>${task.assignee.name}</span>` : nothing}
    ${taskDeadline(task)}
    <span>${taskStatus(task.status)}</span>
  </button></li>`;
}

function loadTasks() {
  const host = $('#view-tasks');
  const auth = authContextSnapshot();
  const fresh = loadGenerationFor(host);
  const current = () => fresh() && state.view === 'tasks' && authContextIsCurrent(auth);
  const wanted = requestedTask;
  const scope = !showMine && canAssignTasks() ? 'team' : 'mine';
  requestedTask = null;
  showMine = false;
  const team = scope === 'team';
  const title = team ? 'Задачи' : 'Мои задачи';
  if (!can('tasks.view') && !canAssignTasks()) {
    render(dataState('error', 'Задачи недоступны.'), mount(host));
    return;
  }

  let filters = blankFilters();
  let data = null;
  let error = false;
  let request = null;
  const heading = () => $('#tasks-heading', host);
  function open(id) {
    if (!current()) return;
    const returnFocusTo = () => current() ? $(`[data-team-task="${id}"]`, host) || heading() : null;
    openTaskDetails(id, { returnFocusTo, onChanged: task => {
      if (!team && data) data.tasks = updateMine(data.tasks, task);
      refresh();
    } });
  }
  async function refresh() {
    if (!current()) return;
    request?.abort();
    const started = new AbortController();
    request = started;
    error = false;
    draw();
    try {
      const result = await readTasks(scope, { signal: started.signal });
      if (!current() || request !== started) return;
      data = result;
      if (filters.assignee && !data.tasks.some(t => String(t.assignee.id) === filters.assignee)) filters.assignee = '';
    } catch {
      if (!current() || request !== started) return;
      error = true;
    }
    draw();
  }
  function draw() {
    const people = [...new Map((data?.tasks || []).map(task => [task.assignee.id, task.assignee])).values()]
      .sort((a, b) => a.name.localeCompare(b.name, 'ru'));
    const rows = data ? sortTasks(data.tasks.filter(task => (!filters.status || task.status === filters.status)
      && (!filters.assignee || String(task.assignee.id) === filters.assignee) && teamDueMatches(task, filters.due, data.today))) : [];
    const update = patch => {
      const reset = Object.values(patch).every(value => !value);
      const button = document.activeElement;
      filters = { ...filters, ...patch };
      draw();
      if (reset && !button?.isConnected) $('.task-filters select', host)?.focus({ preventScroll: true });
    };
    render(html`<div class="task-page${team ? ' task-team' : ''}">
      <header class="page-head"><h2 id="tasks-heading" tabindex="-1">${title}</h2><div class="spacer"></div>
        ${team ? html`<button type="button" class="btn btn-primary" data-new-task aria-haspopup="dialog"
          @click=${() => openTaskForm({ onSaved: refresh, returnFocusTo: () => $('[data-new-task]', host) || heading() })}>Новая задача</button>`
        : canAssignTasks() ? html`<button type="button" class="btn" @click=${() => navigate('tasks')}>Командные задачи</button>` : nothing}
      </header>
      ${state.user?.employee_id != null && !state.user.impersonated ? html`<details class="task-push-settings">
        <summary>Уведомления о задачах</summary><div data-task-push></div>
      </details>` : nothing}
      ${data ? taskFilters(filters, people, team, update) : nothing}
      ${error ? dataState('error', 'Не удалось загрузить задачи.', html`<button type="button" class="btn btn-sm"
        @click=${() => { heading().focus({ preventScroll: true }); refresh(); }}>Повторить</button>`) : nothing}
      ${data ? (rows.length ? html`<ul class="task-list" aria-label=${title}>
        ${rows.map(task => teamTaskRow(task, team, () => open(task.id)))}</ul>`
        : dataState('empty', Object.values(filters).some(Boolean) ? 'Задач по выбранным фильтрам нет' : 'Задач пока нет'))
        : error ? nothing : dataState('loading', 'Загружаем задачи…')}
    </div>`, mount(host));
    mountTaskPush($('[data-task-push]', host));
  }

  refresh();
  if (wanted && authContextIsCurrent(wanted.auth)) open(wanted.id);
}

function myTaskRow(task, busy, open, change) {
  const next = task.status === 'todo' ? 'in_progress' : 'done';
  return html`<li class="task-mine-row" data-my-task=${task.id}>
    <div><button type="button" class="btn btn-ghost task-mine-title" data-my-task-open
      aria-haspopup="dialog" @click=${() => open(task.id)}>${task.title}</button>
      <div class="task-mine-meta">${taskDeadline(task)} ${taskStatus(task.status)}</div>
    </div>
    ${task.can_progress ? html`<button type="button" class="btn btn-sm" data-my-task-progress ?disabled=${busy !== null}
      @click=${() => change(task, next)}>${next === 'in_progress' ? 'Взять в работу' : 'Выполнить'}</button>` : nothing}
  </li>`;
}

export function createTodayTasks({ current, draw }) {
  let data = null;
  let pending = false;
  let busy = null;
  let error = '';
  let request = 0;
  const panel = () => $('#today-my-tasks');
  const heading = () => $('#today-my-tasks-title');
  const trigger = id => $(`[data-my-task="${id}"] [data-my-task-open]`, panel());

  async function refresh() {
    if (!current() || pending || busy !== null) return;
    const started = ++request;
    pending = true;
    error = '';
    draw();
    try {
      const result = await readTasks('mine', { activeOnly: true });
      if (!current() || request !== started) return;
      data = result;
    } catch {
      if (!current() || request !== started) return;
      error = 'Не удалось загрузить мои задачи.';
    } finally {
      if (current() && request === started) {
        pending = false;
        draw();
      }
    }
  }

  function reflect(task) {
    if (!current() || !data) return;
    ++request;
    pending = false;
    data.tasks = updateMine(data.tasks, task);
    draw();
  }

  async function change(task, status) {
    if (!current() || busy !== null) return;
    ++request;
    pending = false;
    busy = task.id;
    error = '';
    const previous = document.activeElement;
    draw();
    let conflict = false;
    try {
      reflect(await api(`/api/tasks/${task.id}`, { method: 'PATCH',
        body: { status, revision: task.revision }, silent: true }));
    } catch (problem) {
      if (!current()) return;
      conflict = problem.statusCode === 409;
      if (!conflict) error = problem.message;
    } finally {
      if (current()) {
        busy = null;
        if (conflict) await refresh();
        if (!current()) return;
        if (conflict && !error) error = 'Задача изменилась. Список обновлён.';
        const restore = document.activeElement === document.body || document.activeElement === previous;
        draw();
        if (restore) {
          const next = $(`[data-my-task="${task.id}"] [data-my-task-progress]`, panel()) || heading();
          next?.focus({ preventScroll: true });
        }
      }
    }
  }

  function open(id) {
    if (!current()) return;
    openTaskDetails(id, { onChanged: reflect, returnFocusTo: () => current() ? trigger(id) || heading() : null });
  }

  function view() {
    const active = sortTasks((data?.tasks || []).filter(task => task.status !== 'done'));
    const overdue = active.filter(task => task.overdue);
    const today = active.filter(task => !task.overdue && taskDay(task) === data.today);
    const upcoming = active.filter(task => !task.overdue && taskDay(task) > data.today);
    const list = tasks => html`<ul class="task-list">${tasks.map(task => myTaskRow(task, busy, open, change))}</ul>`;
    const group = (label, tasks) => tasks.length ? html`<div class="task-mine-group"><h4>${label}</h4>${list(tasks)}</div>` : nothing;
    return html`<section class="task-mine" id="today-my-tasks" aria-labelledby="today-my-tasks-title">
      <h3 class="today-h" id="today-my-tasks-title" tabindex="-1">Мои задачи</h3>
      ${error ? html`<div class="task-mine-error"><span role="status">${error}</span>
        <button type="button" class="btn btn-sm btn-ghost" @click=${() => { heading().focus({ preventScroll: true }); refresh(); }}>Повторить загрузку задач</button></div>` : nothing}
      ${!data && pending ? dataState('loading', 'Загружаем мои задачи…') : nothing}
      ${data ? html`${group('Просрочено', overdue)}${group('На сегодня', today)}
        ${!overdue.length && !today.length ? html`<p class="muted task-mine-empty">Срочных задач нет.</p>` : nothing}
        ${upcoming.length ? html`<details class="task-mine-upcoming">
          <summary>Предстоящие ${upcoming.length}</summary>${list(upcoming)}</details>` : nothing}
      ` : nothing}
      <button type="button" class="btn btn-sm btn-ghost task-mine-more" @click=${openMine}>Все мои задачи</button>
    </section>`;
  }
  return { view, refresh };
}
