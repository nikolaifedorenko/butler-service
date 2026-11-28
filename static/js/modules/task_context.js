import { can } from '../app.js';
import { authContextIsCurrent, authContextSnapshot, toast } from '../core.js';
import { html, nothing } from '../ui/html.js';

export function taskContextAction(source) {
  if (!can('tasks.assign')) return nothing;
  async function open(event) {
    const trigger = event.currentTarget;
    const auth = authContextSnapshot();
    const current = () => authContextIsCurrent(auth) && trigger.isConnected && !trigger.closest('[inert]');
    try {
      const { openTaskForm } = await import('./tasks.js');
      if (current()) await openTaskForm({ source, returnFocusTo: () => trigger });
    } catch (error) {
      if (current()) toast(error.message, 'err');
    }
  }
  return html`<button type="button" class="btn btn-ghost task-context-action" aria-haspopup="dialog" @click=${open}>Поставить задачу</button>`;
}
