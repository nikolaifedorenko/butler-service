/* Excel фонда. Предпросмотр не меняет данные. Загрузка повторяет проверку на сервере. */
import { can } from '../app.js';
import {
  $, dateRu, downloadBlob, expireAuthContext, getCookie, loading, requireAuthOwnership, toast,
} from '../core.js';
import { html, nothing, render } from '../ui/html.js';
import { staysAddDays, staysToday } from './stays_values.js';

async function fundPostFile(url, fields) {
  const fd = new FormData();
  Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
  loading(true);
  try {
    const started = requireAuthOwnership();
    const res = await fetch(url, { method: 'POST', credentials: 'same-origin', body: fd,
      headers: { 'X-CSRF-Token': getCookie('tt_csrf') } });
    if (res.status === 401) { await expireAuthContext(started); throw new Error('Требуется вход'); }
    const d = await res.json().catch(() => ({}));
    requireAuthOwnership(started);
    if (!res.ok) {
      const e = new Error(typeof d.detail === 'string' ? d.detail : d.errors ? 'В файле есть ошибки' : `Ошибка ${res.status}`);
      e.status = res.status;
      e.errors = d.errors || null;
      throw e;
    }
    return d;
  } finally { loading(false); }
}

const FUND_RESET_COUNTS = [['units', 'объектов'], ['reservations', 'броней'], ['guests', 'гостей'],
  ['coverage', 'назначений батлеров'], ['ooo', 'OOO'], ['blocks', 'блоков'], ['versions', 'версий фонда'],
  ['categories', 'категорий'], ['groups', 'узлов'], ['flags', 'флагов']];
const FUND_LOAD_COUNTS = [['categories', 'категорий'], ['groups', 'узлов'], ['flags', 'флагов'], ['units', 'объектов']];

function fundFileErrors(e, openDraft) {
  return html`<div class="card stack" role="alert">
    ${e.errors ? html`<h2>Исправьте файл</h2>${e.errors.map(x =>
      html`<div class="note">${x.sheet || 'файл'}${x.row ? `, строка ${x.row}` : ''}: ${x.message}</div>`)}`
      : html`<div class="note">${e.message}</div>`}
    ${e.status === 409 && openDraft ? html`<button type="button" @click=${openDraft}>Открыть черновик</button>` : nothing}
  </div>`;
}

function fundResetPreview(p, sync) {
  const list = (pairs, counts) => pairs.map(([k, t]) => `${counts[k] ?? 0} ${t}`).join(', ');
  return html`<div class="card stack">
    <h2>Будет удалено</h2><p>${list(FUND_RESET_COUNTS, p.counts)}</p>
    <h2>Будет загружено</h2><p>${list(FUND_LOAD_COUNTS, p.will_load)}</p>
    ${p.detached_tasks > 0 ? html`<div class="note">Задачи останутся. Количество задач,
      которые потеряют связь с гостем или бронью — ${p.detached_tasks}. Прежние связи будут в листе «Связи задач».</div>` : nothing}
    ${p.warnings.map(w => html`<div class="note">${w}</div>`)}
    <label>Для замены введите слово ЗАМЕНИТЬ <input id="fu-word" autocomplete="off" @input=${sync}></label>
  </div>`;
}

function fundImportPreview({ counts }) {
  const rows = [['Номера', counts.units], ['Разделы', counts.groups], ['Категории', counts.categories]];
  return html`<div class="card stack">
    <h2>Проверка пройдена</h2>
    <div class="scroll"><table><thead><tr>
      <th>В черновике</th><th>Добавится</th><th>Изменится</th><th>Будет выведено</th>
    </tr></thead><tbody>${rows.map(([name, n]) => html`<tr>
      <th scope="row">${name}</th><td>${n.added}</td><td>${n.changed}</td><td>${n.retired}</td>
    </tr>`)}</tbody></table></div>
    <p>Особенности · новых ${counts.flags.created} · переименований ${counts.flags.renamed} · изменений цвета ${counts.flags.recoloured}</p>
    <div class="note">Файл создаст черновик. Изменения справочника особенностей вступят в силу сразу и сохранятся при удалении черновика.</div>
  </div>`;
}

export function fundExcel(data, editing, rerender, go, setView) {
  const resetOk = can('stays.reset') && !data.dicts.in_production;
  const today = staysToday();
  const template = () => downloadBlob(`/api/stays/fund/export?date=${today}`, `fund-${today}.xlsx`);
  const openDraft = () => { setView('draft'); go('units'); };
  let checked = null;
  let generation = 0;
  const sync = form => {
    const reset = form.mode.value === 'reset';
    $('#fu-draft', form).hidden = reset;
    if (form.day) form.day.disabled = reset;
    $('#fu-reset', form).hidden = !reset;
    const action = $('#fu-go', form);
    action.textContent = checked ? (reset ? 'Заменить всё' : 'Применить файл') : 'Проверить';
    action.className = reset && checked ? 'red' : 'primary';
    action.disabled = reset ? !!checked && $('#fu-word', form).value !== 'ЗАМЕНИТЬ' : !!data.draft;
    $('#fu-cancel', form).parentElement.hidden = !checked;
  };
  const drop = event => {
    const form = event.target.form;
    generation++;
    checked = null;
    render(nothing, $('#fu-out', form));
    sync(form);
  };
  const submit = async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const file = form.upload.files[0];
    if (!file) { toast('Выберите файл', 'err'); return; }
    const reset = form.mode.value === 'reset';
    const fields = reset ? { file } : { file, valid_from: form.day.value };
    const request = ++generation;
    const action = $('#fu-go', form);
    const out = $('#fu-out', form);
    action.disabled = true;
    const inputs = $('fieldset', form);
    inputs.disabled = !!checked;
    $('#fu-cancel', form).disabled = !!checked;
    try {
      if (!checked) {
        const url = reset ? '/api/stays/fund/reset?preview=1' : '/api/stays/fund/import/preview';
        const result = await fundPostFile(url, fields);
        if (request !== generation || !form.isConnected) return;
        checked = result;
        render(reset ? fundResetPreview(result, () => sync(form)) : fundImportPreview(result), out);
        sync(form);
        out.scrollIntoView({ block: 'nearest' });
      } else if (reset) {
        $('#fu-word', form).disabled = true;
        const r = await fundPostFile('/api/stays/fund/reset', {
          file, confirm: $('#fu-word', form).value, fingerprint: checked.fingerprint,
        });
        toast(`Фонд заменён: объектов ${r.loaded.units} · копия ${r.backup}`);
        downloadBlob(r.backup_url, r.backup);
        setView(null);
        go('units');
      } else {
        const r = await fundPostFile('/api/stays/fund/import', { ...fields, preview_token: checked.preview_token });
        const n = ['units', 'categories', 'groups', 'flags'].reduce((s, k) => s + (r.diff[k]?.length || 0), 0);
        toast(`Черновик с ${dateRu(r.valid_from)} · изменений: ${n}${r.retired.length ? ` · будут выведены: ${r.retired.length}` : ''}`);
        openDraft();
      }
    } catch (e) {
      if (request !== generation || !form.isConnected) return;
      checked = null;
      inputs.disabled = false;
      render(fundFileErrors(e, reset ? null : openDraft), out);
      sync(form);
    }
  };

  // Смена версии создаёт новую форму, чтобы ответ прежней проверки не попал в неё.
  const root = document.createElement('div');
  render(html`<div class="stack">
    <div class="section stack"><h1>Импорт Excel</h1>
      <p>Скачайте шаблон с опубликованным фондом на сегодня. Работа с копией файла сохранит ID номеров, разделов и особенностей.</p>
    </div>
    <form class="stack" @submit=${submit}>
      <div class="grid">
        <div class="card stack"><h2>1. Подготовьте файл</h2>
          <p>Начните с типов и категорий. Для вложенных разделов укажите путь через /, например «Корпус А / Крыло 1». Родительский раздел добавьте отдельной строкой.</p>
          <div class="row"><button type="button" @click=${template}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
              <path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"></path>
            </svg>Шаблон с текущим фондом</button>
            <button type="button" @click=${e => $('#fu-sample', e.target.form).toggleAttribute('hidden')}>Пример</button></div>
          <div id="fu-sample" hidden>
            <p>Категории · СТ · Стандарт · Номер · 1</p><p>Дерево · Корпус А</p>
            <p>Флаги · Балкон · #406481</p><p>Объекты · 101 · СТ · Корпус А · этаж 1 · Балкон — да</p>
          </div>
        </div>
        <div class="card stack"><h2>2. Проверьте данные</h2>
          <p>Выберите .xlsx до 10 МБ. Сервер проверит файл без записи изменений.</p>
          <fieldset class="stack" style="border:0;padding:0;margin:0;min-width:0">
            <div class="fields">
              <label>Режим<select id="fu-mode" name="mode" @change=${drop}>
                <option value="draft">Черновиком с даты</option>
                ${resetOk ? html`<option value="reset">Начальная загрузка (заменить всё)</option>` : nothing}
              </select></label>
              <div id="fu-draft">${data.draft ? html`<p>С ${dateRu(data.draft.valid_from)} уже есть версия в работе. В фонде черновик один.</p>
                <button type="button" @click=${openDraft}>Открыть черновик</button>`
                : html`<label>С даты<input id="fu-date" name="day" required type="date" min=${today} value=${staysAddDays(today, 1)}
                  @input=${drop} @change=${drop}></label>`}</div>
            </div>
            <div class="note" id="fu-reset" hidden>Все брони, гости, назначения батлеров, OOO, блоки и версии фонда будут удалены.
              Метки, настраиваемые поля, сопровождение, надбавки и лимит останутся. Перед заменой сохраняется копия.</div>
            <input id="fu-file" name="upload" type="file" accept=".xlsx" aria-label="Файл Excel" @change=${drop}>
          </fieldset>
        </div>
      </div>
      <div id="fu-out" aria-live="polite"></div>
      <div class="row"><span hidden><button type="button" id="fu-cancel" @click=${drop}>Отмена</button></span>
        <button type="submit" class="primary" id="fu-go" ?disabled=${!!data.draft}>Проверить</button></div>
    </form>
    <div class="card stack" id="fu-guide"><h2>Как заполнить четыре листа</h2>
      <div class="help"><b>Категории</b>　Код · название · вид из справочника · вес больше нуля · сопровождение · порядок</div>
      <div class="help"><b>Дерево</b>　Название раздела · путь родителя · сопровождение · порядок</div>
      <div class="help"><b>Флаги</b>　Название особенности · цвет #RRGGBB</div>
      <div class="help"><b>Объекты</b>　Номер · код категории · путь · этаж · характеристики · сосед за смежной дверью · флаги</div>
      <small>Сохраните заголовки и ID. У новых строк оставьте ID пустым. Для ведущих нулей задайте текстовый формат.
        Площадь можно оставить пустой. Для сопровождения и флагов укажите «да» или «нет».
        Если убрать строку существующего номера, он будет выведен из фонда с даты версии.</small>
    </div>
  </div>`, root);
  return html`${root}`;
}
