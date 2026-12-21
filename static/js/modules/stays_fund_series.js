/* Серия всегда отправляется явным списком из предпросмотра, с ревизией снимка. */
import { api, closeModal, openModal, toast } from '../core.js';
import { html, nothing, render } from '../ui/html.js';
import { fieldRow } from '../ui/form.js';

const parts = text => text.split(/[,;\n\t]+/).map(s => s.trim()).filter(Boolean);
const limit = 3000;
const key = label => label.toLowerCase();
const number = (name, title, value, min = 0, max = 999999) => fieldRow(title,
  html`<input type="number" name=${name} value=${value} min=${min} max=${max} required>`);
const input = (name, title, hint, length) => fieldRow(title,
  html`<input name=${name} placeholder=${hint} maxlength=${length}>`);
const select = (name, title, options) => fieldRow(title,
  html`<select name=${name}>${options.map(([id, label]) => html`<option value=${id}>${label}</option>`)}</select>`);

function featureFields(snap) {
  const groups = [...snap.flag_groups, { id: null, title: 'Без группы', multiple: true }];
  return groups.map(group => {
    const flags = snap.flags.filter(f => !f.archived && (f.group_id ?? null) === group.id);
    if (!flags.length) return nothing;
    return html`<fieldset><legend>${group.title}</legend>
      ${flags.map(f => html`<label class="chk"><input type=${group.multiple ? 'checkbox' : 'radio'}
        name=${'group' + group.id} value=${f.id} data-feature> ${f.title}</label>`)}
      ${group.multiple ? nothing : html`<label class="chk"><input type="radio" name=${'group' + group.id}
        value="" checked> Не выбирать</label>`}
    </fieldset>`;
  });
}

function controls(snap, mode) {
  const nodes = new Map(snap.groups.map(g => [g.id, g.title]));
  const groups = snap.groups.map(g => [g.id, g.path.map(id => nodes.get(id)).join(' / ')]);
  const copy = mode === 'copy';
  if (mode === 'assign') groups.unshift(['*', 'Все разделы']);
  return html`
    ${select('node', 'Раздел отеля', [['', 'Без раздела'], ...groups])}
    ${mode === 'create' ? select('category', 'Категория', snap.categories.map(c => [c.id, c.title])) : nothing}
    ${copy ? html`${input('source', 'Исходный этаж', '2', 8)}
      ${input('targets', 'Новые этажи через запятую', '3, 4, 5', 500)}
      <div class="series-pair">${input('prefix', 'Префикс', 'А-', 30)}${number('digits', 'Цифр после этажа', 2, 1, 6)}</div>
      ${select('format', 'Нумерация', [['suffix', 'Сохранить окончания'], ['order', 'По порядку с 01']])}
      <p>Для А-201 укажите префикс А- и две цифры. Пары с дверью копируются вместе.</p>`
    : html`${select('layout', 'Нумерация', [['range', 'Диапазон'], ['floors', 'По этажам'], ['list', 'Свой список']])}
      <div data-for="list">${fieldRow('Номера через запятую или по одному в строке',
        html`<textarea rows="3" name="names" placeholder="101, 103, Вилла 1"></textarea>`)}</div>
      <div data-for="range list">${input('floor', 'Этаж', 'Не указан', 8)}</div>
      <div class="series-pair" data-for="floors">${number('low', 'С этажа', 1)}${number('high', 'По этаж', 3)}</div>
      <div data-for="range floors">
        <div class="series-pair">${number('start', 'От', 1)}${number('end', 'До', 10)}
          ${input('prefix', 'Префикс', 'А-', 30)}${number('digits', 'Цифр минимум', 2, 1, 12)}</div>
        ${select('rule', 'Какие номера', [['all', 'Все номера'], ['even', 'Только чётные'],
          ['odd', 'Только нечётные'], ['step', 'С заданным шагом']])}
        <div data-step>${number('step', 'Шаг нумерации', 2, 1)}</div>
      </div>`}
    ${input('skip', 'Исключить номера или диапазоны', '113, 121, 135–141', 5000)}
    ${input('ends', 'Исключить окончания', '13, 14', 500)}
    ${mode === 'assign' ? html`${select('action', 'Действие', [['add', 'Назначить'], ['remove', 'Снять']])}
      <p>При назначении в группе с одним вариантом прежнее значение заменится.</p>` : nothing}
    ${copy ? nothing : featureFields(snap)}
  `;
}

function generate(f) {
  if (f.layout === 'list') return parts(f.names).map(label => ({ label, floor: f.floor }));
  const floors = f.layout === 'floors';
  const lo = floors ? +f.low : 0;
  const hi = floors ? +f.high : 0;
  const start = +f.start;
  const end = +f.end;
  if (lo > hi || start > end) throw Error('Начало диапазона больше конца.');
  if ((hi - lo + 1) * (end - start + 1) > limit) throw Error('До 3 000 номеров за раз.');
  const rows = [];
  for (let floor = lo; floor <= hi; floor++) {
    for (let n = start; n <= end; n++) {
      if ((f.rule === 'even' && n % 2) || (f.rule === 'odd' && !(n % 2))
          || (f.rule === 'step' && (n - start) % +f.step)) continue;
      const raw = (floors ? String(floor) : '') + String(n).padStart(+f.digits, '0');
      rows.push({ label: f.prefix + raw, raw, floor: floors ? String(floor) : f.floor });
    }
  }
  return rows;
}

function copies(snap, f, node) {
  const source = f.source.trim();
  const units = snap.units.filter(u => u.floor === source && u.group_id === node);
  const floors = parts(f.targets);
  if (!source || !units.length || !floors.length) throw Error('Укажите этаж с номерами и новые этажи.');
  if (units.length * floors.length > limit) throw Error('До 3 000 номеров за раз.');
  const occupied = new Set(snap.units.filter(u => u.group_id === node).map(u => u.floor));
  return floors.flatMap(floor => {
    if (!/^\d{1,4}$/.test(floor) || occupied.has(floor)) throw Error('Этаж занят или указан неверно: ' + floor);
    occupied.add(floor);
    const labels = new Map(units.map((u, i) => {
      const digits = u.label.match(/\d+$/)?.[0];
      const suffix = f.format === 'suffix' && digits ? digits.slice(-f.digits) : String(i + 1);
      return [u.id, f.prefix + floor + suffix.padStart(+f.digits, '0')];
    }));
    return units.map(u => ({
      label: labels.get(u.id), floor, category_id: u.category_id, group_id: node,
      flags: u.flags, area: u.area, bedrooms: u.bedrooms, capacity: u.capacity,
      linked_label: labels.get(u.linked_unit_id),
    }));
  });
}

function exceptions(f, missed) {
  const ends = parts(f.ends || "");
  if (ends.some(v => !/^\d+$/.test(v))) throw Error('В окончаниях допустимы только цифры.');
  const rules = parts(f.skip || "").map(text => {
    missed.add(text);
    const match = /^(\d+)\s*[-–—]\s*(\d+)$/.exec(text);
    if (!match) return [text, r => r.label === text || r.raw === text];
    if (+match[1] > +match[2]) throw Error('Проверьте границы исключения.');
    return [text, r => +r.raw >= +match[1] && +r.raw <= +match[2]];
  });
  return r => {
    let off = ends.some(s => r.label.endsWith(s));
    for (const [text, matches] of rules) if (matches(r)) {
      missed.delete(text);
      off = true;
    }
    return off;
  };
}

function bindSeries(modal, snap, mode, rerender) {
  const inline = modal.matches('[data-fund-series-form]');
  const form = inline ? modal : modal.querySelector('form');
  const panel = modal.querySelector('#series-preview');
  const save = modal.querySelector('#series-save');
  const assigning = mode === 'assign';
  const existing = new Map(snap.units.map(u => [assigning ? u.label : key(u.label), u]));
  const manual = new Set();
  let anchor = -1;
  let command;
  function preview() {
    command = null;
    save.disabled = true;
    const f = Object.fromEntries(new FormData(form));
    for (const block of form.querySelectorAll('[data-for]')) {
      block.hidden = !block.dataset.for.split(' ').includes(f.layout);
    }
    if (inline) {
      save.textContent = 'Добавить номера · 0';
      if (form.elements.step) form.elements.step.disabled = f.rule !== 'step';
      f.step = form.elements.step?.value;
    } else if (mode !== 'copy') form.querySelector('[data-step]').hidden = f.rule !== 'step';
    try {
      if ([...form.querySelectorAll('input:invalid')].some(el => !el.closest('[hidden]'))) {
        throw Error('Проверьте границы, шаг и количество цифр.');
      }
      const node = f.node === '' ? null : Number(f.node);
      const flags = selectedFlags(form);
      const rows = mode === 'copy' ? copies(snap, f, node) : generate(f);
      if (rows.length > limit) throw Error('До 3 000 номеров за раз.');
      const missed = new Set();
      const excluded = exceptions(f, missed);
      const selected = rows.map((r, i) => excluded({ raw: r.label, ...r }) === manual.has(i));
      const chosen = rows.filter((_, i) => selected[i]);
      const labels = new Set();
      const ids = [];
      const errors = new Set();
      const duplicates = new Set();
      for (const r of chosen) {
        const k = assigning ? r.label : key(r.label);
        const unit = existing.get(k);
        if (labels.has(k) || (!assigning && unit)) {
          duplicates.add(r);
          errors.add('Повторяется номер ' + r.label);
        }
        if (r.label.length > 40 || r.floor.length > 8) errors.add('До 40 знаков в номере и 8 в этаже.');
        labels.add(k);
        if (assigning) {
          if (!unit || (f.node !== '*' && node !== unit.group_id) || (r.floor && r.floor !== unit.floor)) {
            errors.add('Не найден номер ' + r.label);
          } else ids.push(unit.id);
        }
      }
      if (chosen.some(r => r.linked_label && !labels.has(key(r.linked_label)))) {
        errors.add('Для соединительной двери выберите оба номера.');
      }
      if (!chosen.length) errors.add('Выберите хотя бы один номер.');
      if (assigning && !flags.length) errors.add('Укажите особенности.');
      if (mode === 'create' && !f.category) errors.add('Сначала создайте категорию.');
      const toggle = (event, i) => {
        const from = event.shiftKey && anchor >= 0 ? anchor : i;
        const value = from === i ? !selected[i] : selected[from];
        for (let j = Math.min(i, from); j <= Math.max(i, from); j++) {
          if (selected[j] === value) continue;
          if (manual.has(j)) manual.delete(j);
          else manual.add(j);
        }
        anchor = i;
        preview();
      };
      if (inline) {
        save.textContent = 'Добавить номера · ' + chosen.length;
        const reset = () => {
          manual.clear();
          anchor = -1;
          preview();
        };
        render(html`<div class="stack">
          <div class="between" id="series-summary"><b aria-live="polite">Выбрано ${chosen.length} из ${rows.length}</b>
            <small>Исключено ${rows.length - chosen.length}</small></div>
          <div role="status" class="note" ?hidden=${!errors.size}>${[...errors].slice(0, 5).join(' · ')}</div>
          ${missed.size ? html`<small>Вне последовательности: ${[...missed].join(', ')}</small>` : nothing}
          <div class="numlist">${rows.map((r, i) => html`
            ${f.layout === 'floors' && rows[i - 1]?.floor !== r.floor ? html`<b class="full">Этаж ${r.floor}</b>` : nothing}
            <button type="button" data-series-item class=${!selected[i] ? 'off' : duplicates.has(r) ? 'dup' : 'on'}
              aria-pressed=${selected[i]} @click=${e => toggle(e, i)}>${r.label}</button>`)}</div>
          <div class="row"><button type="button" class="mini" ?disabled=${!manual.size} @click=${reset}>Снять ручные правки</button>
            <small>Перечёркнутые не добавятся</small></div></div>`, panel);
      } else render(html`<p id="series-summary" aria-live="polite">Выбрано ${chosen.length} из ${rows.length}
        · Исключено ${rows.length - chosen.length}</p>
        <div class="series-grid">${rows.map((r, i) => html`<button type="button" class="btn btn-sm"
          data-series-item aria-pressed=${selected[i]} @click=${e => toggle(e, i)}><span>${r.label}</span></button>`)}</div>
        <p role="status">${[...errors].slice(0, 5).join(' · ')}</p>`, panel);
      if (errors.size) return;
      command = assigning ? { unit_ids: ids, flags, remove: f.action === 'remove' } : {
        units: mode === 'copy' ? chosen : chosen.map(r => ({
          label: r.label, floor: r.floor, group_id: node, category_id: Number(f.category), flags,
        })),
      };
      save.disabled = false;
    } catch (error) {
      render(html`<p role="alert">${error.message}</p>`, panel);
    }
  }
  form.onsubmit = event => event.preventDefault();
  form.oninput = event => {
    if (['layout', 'names', 'rule', 'start', 'end', 'step', 'low', 'high', 'prefix', 'digits',
      'skip', 'ends', 'source', 'targets', 'format'].includes(event.target.name)
        || (mode === 'copy' && event.target.name === 'node')) {
      manual.clear();
      anchor = -1;
    }
    preview();
  };
  save.onclick = async () => {
    const body = { ...command, draft_id: snap.version.id, rev: snap.version.rev };
    save.disabled = true;
    form.inert = true;
    try {
      if (assigning) await api('/api/stays/fund/draft/assign-features', { method: 'PUT', body });
      else await api('/api/stays/fund/draft/series', { method: 'POST', body });
      if (!inline && save.isConnected) closeModal();
      toast('Черновик фонда обновлён');
      rerender();
    } catch (error) {
      if (error.payload?.code !== 'stale_fund_draft') save.disabled = form.inert = false;
      else if (inline) {
        // Старая ревизия остаётся доступной для сверки и копирования до явного перехода.
        form.inert = false;
        const refresh = form.querySelector('[data-series-refresh]');
        for (const field of form.querySelectorAll('input:not([type=checkbox]), textarea')) field.readOnly = true;
        for (const field of form.querySelectorAll('input[type=checkbox], select, button:not([data-series-refresh])')) {
          field.disabled = true;
        }
        refresh.querySelector('[data-series-current]').hidden = true;
        refresh.querySelector('[data-series-latest]').hidden = false;
        refresh.focus();
      } else rerender();
      const status = panel.querySelector('[role=status]');
      status.hidden = false;
      status.textContent = error.message;
    }
  };
  preview();
}

export function openFundSeries(snapshot, rerender, mode) {
  const titles = { create: 'Создать серию', assign: 'Массовое назначение', copy: 'Скопировать этаж' };
  openModal({
    title: titles[mode], wide: true,
    body: html`<div class="series-layout"><form>${controls(snapshot, mode)}</form>
      <section><h3>Предпросмотр</h3>
        <p class="muted">Нажмите номер, чтобы исключить или вернуть его. Shift выделяет диапазон.</p>
        <div id="series-preview"></div></section></div>`,
    footer: html`<button type="button" class="btn" @click=${closeModal}>Отмена</button>
      <button type="button" class="btn btn-primary" id="series-save">Применить к черновику</button>`,
    onMount: modal => bindSeries(modal, snapshot, mode, rerender),
  });
}

function featurePicker(snap) {
  const groups = [...snap.flag_groups, { id: null, title: 'Без группы', multiple: true }];
  return html`<div class="stack pick">${groups.map(group => {
    const flags = snap.flags.filter(f => !f.archived && (f.group_id ?? null) === group.id);
    if (!flags.length) return nothing;
    const color = group.color || '#32604e';
    function choose(event) {
      if (group.multiple || !event.target.checked) return;
      for (const input of event.currentTarget.querySelectorAll('input')) input.checked = input === event.target;
    }
    return html`<div class="stack" style=${'--c:' + color}>
      <b><i class="dot"></i>${group.title}${group.required ? ' *' : ''}
        <small>${group.multiple ? '' : 'один вариант'}</small></b>
      <div class="row" @input=${choose}>${flags.map(f => html`<label class="choice2">
        <input type="checkbox" data-feature value=${f.id}><span>${f.title}</span></label>`)}</div>
    </div>`;
  })}</div>`;
}

const selectedFlags = form => [...form.querySelectorAll('[data-feature]:checked')].map(el => Number(el.value));
const dropdown = (name, title, options) => html`<label>${title}<select name=${name}>
  ${options.map(([id, label]) => html`<option value=${id}>${label}</option>`)}</select></label>`;
const categories = snap => snap.categories.map(c => [c.id, c.code ? c.code + ' · ' + c.title : c.title]);

function numbering(layout) {
  const floors = layout === 'floors';
  const floor = html`<label>Этаж<input name="floor" value="1" maxlength="8"></label>`;
  const prefix = html`<label>Префикс<input name="prefix" placeholder="А-" maxlength="30"></label>`;
  const num = (name, label, value, min = 0, max = 999999) => html`<label>${label}
    <input type="number" name=${name} value=${value} min=${min} max=${max} required></label>`;
  if (layout === 'list') return html`${floor}
    <textarea rows="5" name="names" aria-label="Список номеров" placeholder="101, 102, Villa 01&#10;или по одному на строке"></textarea>`;
  return html`<div class="fields">
    ${floors ? num('low', 'Первый этаж', 1) : floor}
    ${floors ? num('high', 'Последний этаж', 3) : prefix}
    ${num('start', floors ? 'Номера от' : 'От', floors ? 1 : 101)}
    ${num('end', 'До', floors ? 20 : 130)}
    ${dropdown('rule', 'Нумерация', [['all', 'Все номера'], ['even', 'Чётные'], ['odd', 'Нечётные'], ['step', 'С шагом']])}
    ${num('step', 'Шаг от первого номера', 2, 1)}
    ${floors ? prefix : nothing}
    ${num('digits', floors ? 'Цифр после этажа' : 'Минимум цифр', floors ? 2 : 1, 1, 12)}
    <label>Исключить окончания<input name="ends" placeholder="13, 14" maxlength="500"></label>
    <label>Исключить номера или диапазоны<input name="skip" placeholder="103, 107–111" maxlength="5000"></label>
  </div><small>Шаг 2 — через один. На каждом этаже последовательность начинается заново. Исключения можно указать без префикса.</small>`;
}

export function fundSeriesView(snap, go) {
  if (!snap.categories.length) return html`<div class="card stack"><div class="empty">
    <h2>Нужна категория</h2><p>Добавьте тип размещения и категорию.</p>
    <button class="primary" @click=${() => go('directories')}>Типы и категории →</button></div></div>`;
  const nodes = new Map(snap.groups.map(g => [g.id, g.title]));
  const groups = snap.groups.map(g => [g.id, g.path.map(id => nodes.get(id)).join(' / ')]);
  return html`<div class="stack">
    <div class="section stack"><h1>Добавление номеров</h1>
      <p>Нажимайте на номера в предпросмотре, чтобы исключать и возвращать их. С Shift можно выбрать целый интервал.</p></div>
    <form data-fund-series-form class="grid">
      <div class="stack"><div class="card stack"><h2>Параметры группы</h2>
        <div class="fields">${dropdown('node', 'Расположение', [['', 'Весь отель · без раздела'], ...groups])}
          ${dropdown('category', 'Категория', categories(snap))}</div>
        <input type="hidden" name="layout" value="range">
        <div class="row">${[['range', 'Диапазон'], ['list', 'Список'], ['floors', 'По этажам']].map(([mode, label]) =>
          html`<button type="button" data-series-mode=${mode}>${label}</button>`)}</div>
        <div class="stack" data-numbering></div></div>
        <div class="card stack"><div class="between"><h2>Особенности</h2><small>Для всей группы</small></div>
          ${featurePicker(snap)}</div>
      </div>
      <div class="card stack sticky"><h2>Предпросмотр</h2><div id="series-preview"></div>
        <button type="button" class="primary" id="series-save" disabled></button>
        <button type="button" class="ghost" data-series-refresh @click=${() => go('units')}>
          <span data-series-current>Открыть фонд · ${snap.units.length}</span>
          <span data-series-latest hidden>Открыть актуальный список</span>
        </button>
      </div>
    </form></div>`;
}

export function mountFundSeries(host, snap, rerender, node = null) {
  const form = host.querySelector('[data-fund-series-form]');
  if (!form) return;
  if (snap.groups.some(group => group.id === node)) form.elements.node.value = String(node);
  const modes = form.querySelectorAll('[data-series-mode]');
  const layout = form.elements.layout;
  function activate(mode) {
    const previous = new FormData(form);
    layout.value = mode;
    for (const button of modes) {
      const active = button.dataset.seriesMode === mode;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    }
    const container = form.querySelector('[data-numbering]');
    render(numbering(mode), container);
    for (const control of container.querySelectorAll('input')) control.value = control.defaultValue;
    for (const name of ['prefix', 'floor', 'rule', 'ends', 'step']) {
      if (previous.has(name) && form.elements[name]) form.elements[name].value = previous.get(name);
    }
  }
  for (const button of modes) button.onclick = () => {
    activate(button.dataset.seriesMode);
    layout.dispatchEvent(new Event('input', { bubbles: true }));
  };
  activate(layout.value);
  bindSeries(form, snap, 'create', rerender);
}

export function openSelectedUnits(snap, ids, rerender, onSaved = rerender) {
  const unit_ids = [...ids];
  openModal({
    title: 'Выбрано номеров · ' + unit_ids.length,
    body: html`<form class="fund-assignment stack">
      <div class="fields">${dropdown('category', 'Категория', [['', 'Оставить'], ...categories(snap)])}
        ${dropdown('action', 'Особенности', [['add', 'Добавить'], ['remove', 'Снять'], ['replace', 'Заменить все']])}</div>
      <small>В группах с одним значением новый выбор заменит прежний.</small>
      ${featurePicker(snap)}<div role="alert"></div>
    </form>`,
    footer: html`<button type="button" class="btn" @click=${closeModal}>Отмена</button>
      <button type="button" class="btn btn-primary" data-assignment-save disabled>Сохранить</button>`,
    onMount(modal) {
      const form = modal.querySelector('.fund-assignment');
      const save = modal.querySelector('[data-assignment-save]');
      const error = form.querySelector('[role=alert]');
      form.oninput = () => {
        error.textContent = '';
        save.disabled = !form.elements.category.value && form.elements.action.value !== 'replace' && !selectedFlags(form).length;
      };
      save.onclick = async () => {
        const category = form.elements.category.value;
        const flags = selectedFlags(form);
        const action = flags.length || form.elements.action.value === 'replace' ? form.elements.action.value : 'keep';
        const body = { draft_id: snap.version.id, rev: snap.version.rev, unit_ids, action };
        if (category) body.category_id = Number(category);
        if (action !== 'keep') body.flags = flags;
        form.inert = save.disabled = true;
        try {
          await api('/api/stays/fund/draft/assign-features', { method: 'PUT', body });
          if (save.isConnected) closeModal();
          toast('Изменено номеров: ' + unit_ids.length);
          onSaved();
        } catch (e) {
          error.textContent = e.message;
          if (e.payload?.code === 'stale_fund_draft') rerender();
          else form.inert = save.disabled = false;
        }
      };
    },
  });
}
