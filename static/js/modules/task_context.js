import { can } from '../app.js';
import { authContextIsCurrent, authContextSnapshot, toast } from '../core.js';
import { html, nothing } from '../ui/html.js';

let loadTaskActions;

export function configureTaskContext(loadTasks) {
  loadTaskActions = loadTasks;
}

export function taskContextAction(source) {
  if (!can('tasks.assign')) return nothing;
  async function open(event) {
    const trigger = event.currentTarget;
    const auth = authContextSnapshot();
    const current = () => authContextIsCurrent(auth) && trigger.isConnected && !trigger.closest('[inert]');
    try {
      const { openTaskForm } = await loadTaskActions();
      if (current()) await openTaskForm({ source, returnFocusTo: () => trigger });
    } catch {
      if (current()) toast('Не удалось открыть форму задачи. Обновите страницу и попробуйте ещё раз.', 'err');
    }
  }
  return html`<button type="button" class="btn btn-ghost task-context-action" aria-haspopup="dialog" @click=${open}>Поставить задачу</button>`;
}
