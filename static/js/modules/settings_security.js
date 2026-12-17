import { api, authContextIsCurrent, authContextSnapshot, toast } from '../core.js';
import { registerModule } from '../registry.js';
import { html, mount, render } from '../ui/html.js';

registerModule({ screens: { security: { icon: 'shield', render: renderSecurity } } });

async function renderSecurity(host) {
  const auth = authContextSnapshot();
  const url = '/api/access/password-policy';
  const classes = [
    ['require_lower', 'Строчная буква'], ['require_upper', 'Заглавная буква'],
    ['require_digit', 'Цифра'], ['require_special', 'Спецсимвол'],
  ];
  const container = mount(host);
  const save = async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {
      min_length: Number(data.get('min_length')),
      history_count: Number(data.get('history_count')),
      max_age_days: Number(data.get('max_age_days')) || null,
      ...Object.fromEntries(classes.map(([key]) => [key, data.has(key)])),
    };
    form.querySelector('button').disabled = true;
    try {
      await api(url, { method: 'PUT', body });
      toast('Политика паролей сохранена', 'ok');
    } catch (error) { toast(error.message, 'err'); }
    finally { form.querySelector('button').disabled = false; }
  };
  try {
    const policy = await api(url);
    if (!container.isConnected || !authContextIsCurrent(auth)) return;
    render(html`<div class="page-head"><h2>Безопасность</h2></div>
      <form class="panel" id="security-policy" @submit=${save}>
        <h3>Политика паролей</h3>
        <p>Новые пароли могут содержать латинские буквы, цифры, пробелы и печатные знаки. Максимум 128 символов.</p>
        <label class="field"><span>Минимум символов</span>
          <input name="min_length" type="number" min="1" max="128" required .value=${policy.min_length}></label>
        <fieldset><legend>Обязательные символы</legend>
          ${classes.map(([key, label]) => html`<label class="v4-user-check">
            <input type="checkbox" name=${key} .checked=${policy[key]}>${label}</label>`)}
        </fieldset>
        <label class="field"><span>Сколько предыдущих паролей помнить (0 отключает проверку)</span>
          <input name="history_count" type="number" min="0" required .value=${policy.history_count}></label>
        <label class="field"><span>Срок в сутках (пустое поле отключает срок)</span>
          <input name="max_age_days" type="number" min="1" .value=${policy.max_age_days ?? ''}></label>
        <button class="btn btn-primary">Сохранить</button>
      </form>`, container);
  } catch (error) { toast(error.message, 'err'); }
}
