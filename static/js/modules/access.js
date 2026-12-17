'use strict';

/* ══════════════════════════════════════════════════════════════════
   ПРАВА ДОСТУПА — роли (базовые группы), группы доступа, индивидуальные права
   Модуль на lit-html (ADR-0013, раздел 7).
   ══════════════════════════════════════════════════════════════════ */
import { can, loadPerms } from '../app.js';
import { registerModule } from '../registry.js';
import {
  $, $$, api, authContextIsCurrent, authContextSnapshot, closeModal, confirmDialog, loadGeneration, openModal, roleTitle,
  state, toast,
} from '../core.js';
import { dataState } from '../ui/data_state.js';
import { html, mount, nothing, render } from '../ui/html.js';

state.accessTab = state.accessTab || 'roles';

registerModule({ screens: { access: { icon: 'shield', render: renderAccess, preservesDraft: true } } });

function renderAccess(host, tab) {
  render(html`<div id="view-access"></div>`, mount(host));
  state.accessTab = tab || 'roles';
  return loadAccess();
}

const ACCESS_TABS = [['roles', 'Роли'], ['groups', 'Группы'], ['users', 'Пользователи']];
const canEditTaskRules = () => state.user?.role === 'admin' && !state.user.impersonated && can('tasks.rules');

async function loadAccess() {
  const host = $('#view-access');
  if (!host || state.view !== 'settings' || !can('access.manage')) return;
  const auth = authContextSnapshot(), fresh = loadGeneration('access');
  const current = () => fresh() && state.view === 'settings' && host.isConnected && authContextIsCurrent(auth);
  const tabs = canEditTaskRules() ? [...ACCESS_TABS, ['task-rules', 'Правила задач']] : ACCESS_TABS;
  if (!tabs.some(([id]) => id === state.accessTab)) state.accessTab = 'roles';
  const tab = state.accessTab;
  history.replaceState(null, '', '#/settings/access' + (tab === 'roles' ? '' : '/' + tab));
  const draw = body => render(html`
    <div class="page-head">
      <div><h2>Права доступа</h2><div class="sub">Итоговое право = права роли → группы (запрет сильнее разрешения) →
        индивидуальные права пользователя (решают окончательно)</div></div>
      <div class="spacer"></div>
      <div class="seg" id="ac-tabs">${tabs.map(([t, l]) => html`<button type="button" data-t=${t}
        class=${tab === t ? 'active' : ''} aria-pressed=${tab === t}
        @click=${() => { state.accessTab = t; loadAccess(); }}>${l}</button>`)}</div>
    </div>
    <div id="ac-body">${body}</div>`, mount(host));
  if (tab === 'task-rules') {
    await loadTaskRules(draw, () => current() && canEditTaskRules());
    return;
  }
  try {
    const access = await api('/api/access');
    if (current()) {
      state.access = access;
      draw(({ roles: accessRoles, groups: accessGroups, users: accessUsers })[tab]());
    }
  } catch (e) {
    if (current()) draw(html`<div class="panel"><div class="empty">${e.message}</div></div>`);
  }
}

function readTaskRules(data) {
  if (!Array.isArray(data?.roles) || !Array.isArray(data?.rules)) {
    throw new Error('Не удалось прочитать правила задач.');
  }
  return data;
}

async function loadTaskRules(draw, current) {
  const retrying = document.activeElement?.id === 'task-rules-retry';
  draw(dataState('loading', 'Загружаем правила задач…'));
  try {
    const data = readTaskRules(await api('/api/tasks/rules', { silent: true }));
    if (!current()) return;
    taskRuleMatrix(data, draw, current);
    if (retrying && document.activeElement === document.body) $('#task-rules-title')?.focus();
  } catch {
    if (!current()) return;
    draw(dataState('error', 'Не удалось загрузить правила задач.', html`
      <button type="button" class="btn btn-sm" id="task-rules-retry" @click=${loadAccess}>Повторить</button>`));
    if (retrying && document.activeElement === document.body) $('#task-rules-retry')?.focus();
  }
}

function taskRuleMatrix(data, draw, current) {
  const key = (from, to) => JSON.stringify([from, to]);
  const savedKeys = rules => new Set(rules.map(({ from_role, to_role }) => key(from_role, to_role)));
  let saved = savedKeys(data.rules), draft = new Set(saved), saving = false, error = '';
  const changed = () => saved.size !== draft.size || [...saved].some(pair => !draft.has(pair));
  const sourceRoles = () => data.roles.filter(({ code }) => code !== 'admin');

  async function save() {
    if (!current() || saving || !changed()) return;
    const rules = sourceRoles().flatMap(({ code: from_role }) => data.roles
      .filter(({ code }) => draft.has(key(from_role, code))).map(({ code: to_role }) => ({ from_role, to_role })));
    saving = true;
    error = '';
    paint();
    try {
      const updated = readTaskRules(await api('/api/tasks/rules', { method: 'PUT', body: { rules }, silent: true }));
      if (!current()) return;
      data = updated;
      saved = savedKeys(data.rules);
      draft = new Set(saved);
      toast('Правила задач сохранены', 'ok');
    } catch (e) {
      if (current()) error = e.message;
    } finally {
      saving = false;
      if (current()) paint();
    }
  }

  function paint() {
    draw(html`<section class="panel" aria-labelledby="task-rules-title">
      <h3 class="panel-title" id="task-rules-title" tabindex="-1">Назначение задач по ролям</h3>
      <p class="hint">Администратор может назначать задачи всем активным сотрудникам.</p>
      <div class="table-wrap" role="region" aria-label="Матрица правил задач" tabindex="0">
        <table class="data" aria-label="Кто кому может назначать задачи">
          <thead><tr><th scope="col">Кто назначает</th>${data.roles.map(role =>
            html`<th scope="col">${role.title}</th>`)}</tr></thead>
          <tbody>${sourceRoles().map(from => html`<tr><th scope="row">${from.title}</th>${data.roles.map(to => {
            const pair = key(from.code, to.code);
            return html`<td><label class="v4-user-check"><input type="checkbox"
              aria-label=${`${from.title} → ${to.title}`} .checked=${draft.has(pair)} ?disabled=${saving}
              @change=${event => {
                if (event.currentTarget.checked) draft.add(pair); else draft.delete(pair);
                paint();
              }}></label></td>`;
          })}</tr>`)}</tbody>
        </table>
      </div>
      ${error ? html`<p class="alert danger" role="alert">${error}</p>` : nothing}
      <p><button type="button" class="btn btn-primary" aria-disabled=${saving || !changed()} @click=${save}>
        ${saving ? 'Сохраняем…' : 'Сохранить правила'}
      </button></p>
    </section>`);
  }
  paint();
}

function rightsBySection(permissions, summary, permissionView) {
  const sections = new Map();
  for (const permission of permissions) {
    if (!sections.has(permission.section)) sections.set(permission.section, []);
    sections.get(permission.section).push(permission);
  }
  return html`${Array.from(sections, ([name, rights]) => html`<details class="access-module">
    <summary><span>${name}</span> <small class="muted">${summary(rights)}</small></summary>
    <div>${rights.map(permissionView)}</div>
  </details>`)}`;
}

function rightsSummary(effective) {
  const allowed = new Set(effective);
  return rightsBySection(state.access.permissions,
    rights => `Доступно ${rights.filter(p => allowed.has(p.key)).length} из ${rights.length}`,
    p => html`<div class="v4-perm-row"><span>${p.title}</span>
      <span class=${`badge ${allowed.has(p.key) ? 'ok' : 'muted'}`}>${allowed.has(p.key) ? 'Доступно' : 'Нет доступа'}</span></div>`);
}

function configuredRights(grants) {
  const permissions = state.access.permissions.filter(p => grants[p.key]);
  if (!permissions.length) return html`<span class="muted">Исключений нет</span>`;
  return rightsBySection(permissions, rights => `Настроено: ${rights.length}`,
    p => html`<div class="v4-perm-row"><span>${p.title}</span>
      <span class=${`badge ${grants[p.key] === 'allow' ? 'ok' : 'danger'}`}>
        ${grants[p.key] === 'allow' ? 'Разрешено' : 'Запрещено'}</span></div>`);
}

/* grants — {perm: allow|deny}; baseline — множество прав «по умолчанию» (для подсказки) */
function accessMatrix(grants, baseline, idPrefix) {
  const updateCount = event => {
    const group = event.currentTarget.closest('details');
    const count = $$('select[data-perm]', group).filter(field => field.value !== 'default').length;
    $('[data-grant-count]', group).textContent = count;
  };
  return rightsBySection(state.access.permissions.filter(permission => !permission.admin_only),
    rights => html`Задано вручную: <span data-grant-count>${rights.filter(p => grants[p.key]).length}</span> из ${rights.length}`,
    p => {
      const v = grants[p.key] || 'default';
      const base = baseline ? (baseline.has(p.key) ? ' · разрешено' : ' · запрещено') : '';
      const id = `${idPrefix}-${p.key.replace('.', '_')}`;
      return html`<div class="v4-perm-row"><label for=${id}>${p.title}</label>
          <select data-perm=${p.key} id=${id} @change=${updateCount}>
            <option value="default" ?selected=${v === 'default'}>По умолчанию${base}</option>
            <option value="allow" ?selected=${v === 'allow'}>разрешить</option>
            <option value="deny" ?selected=${v === 'deny'}>запретить</option>
          </select></div>`;
    });
}
function collectMatrix(root) {
  const out = {};
  $$('select[data-perm]', root).forEach(s => { if (s.value !== 'default') out[s.dataset.perm] = s.value; });
  return out;
}

/* Свои роли (ADR-0011): уровень решает, кто управляет учётками с этой ролью, а «назначает» —
   с какими учётками может работать сама роль. Числа — уровни встроенных ролей. */
const ROLE_RANKS = [[10, 'как у сотрудника — учётками управляют супервайзер и выше'],
                    [60, 'как у супервайзера — учётками управляют менеджер и администратор'],
                    [80, 'как у менеджера — учётками управляет только администратор']];
const ROLE_ASSIGNS = [[-1, 'никем — учётками не управляет'], [10, 'сотрудниками'],
                      [60, 'сотрудниками и супервайзерами'], [80, 'всеми, кроме администраторов']];

function roleSettingsModal(r) {
  const opts = (list, cur) => list.map(([v, t]) => html`<option value=${v} ?selected=${v === cur}>${t}</option>`);
  openModal({
    title: r ? `Настройки роли «${r.title}»` : 'Новая роль',
    body: html`<label class="field"><span>Название</span><input type="text" id="rl-title" maxlength="80"
             .value=${r?.title || ''} placeholder="Например: Ночной супервайзер"></label>
      <label class="field"><span>Уровень роли</span><select id="rl-rank">${opts(ROLE_RANKS, r ? r.rank : 10)}</select></label>
      <label class="field"><span>Управляет учётками</span><select id="rl-assign">${opts(ROLE_ASSIGNS, r ? r.max_assignable_rank : -1)}</select></label>
      <p class="hint">Права новой роли пустые — после создания нажмите «Изменить права роли».</p>`,
    footer: html`<button class="btn btn-ghost" data-cancel>Отмена</button><button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      m.querySelector('[data-cancel]').onclick = closeModal;
      m.querySelector('[data-save]').onclick = async () => {
        const body = { title: $('#rl-title', m).value.trim(), rank: +$('#rl-rank', m).value,
                       max_assignable_rank: +$('#rl-assign', m).value };
        try {
          await api(r ? `/api/access/roles/${r.role}/settings` : '/api/access/roles', { method: r ? 'PUT' : 'POST', body });
          closeModal(); toast(r ? 'Роль сохранена' : 'Роль создана', 'ok');
          await loadPerms(); loadAccess();   // названия и назначаемые роли — для формы сотрудника
        } catch (e) { toast(e.message, 'err'); }
      };
    },
  });
}

/* окно с матрицей прав: роль, группа или пользователь отличаются только адресом сохранения */
function matrixModal({ title, subtitle, grants, baseline, prefix, url, ok, hint }) {
  openModal({
    title, subtitle, wide: true,
    body: html`${accessMatrix(grants, baseline, prefix)}${hint ? html`<p class="hint">${hint}</p>` : nothing}`,
    footer: html`<button class="btn btn-ghost" data-cancel>Отмена</button><button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      m.querySelector('[data-cancel]').onclick = closeModal;
      m.querySelector('[data-save]').onclick = async () => {
        try { await api(url, { method: 'PUT', body: { grants: collectMatrix(m) } });
          closeModal(); toast(ok, 'ok'); loadAccess(); } catch (e) { toast(e.message, 'err'); }
      };
    },
  });
}

function accessRoles() {
  const a = state.access;
  const delRole = r => confirmDialog(`Удалить роль «${r.title}»?`, r.users ? `Роль назначена пользователям (${r.users}) — сначала смените им роль.`
      : 'Права роли тоже будут удалены.',
    async () => {
      try { await api(`/api/access/roles/${r.role}`, { method: 'DELETE' }); toast('Роль удалена', 'ok'); await loadPerms(); loadAccess(); }
      catch (e) { toast(e.message, 'err'); }
    }, 'Удалить', true);
  return html`<div class="panel"><button class="btn btn-primary" id="rl-add" @click=${() => roleSettingsModal(null)}>Новая роль</button>
      <span class="hint" style="margin-left:8px">своя роль — например «Ночной супервайзер» или «Бухгалтерия»</span></div>
    ${a.roles.map(r => html`
    <div class="panel"><h3 class="panel-title">${r.title} · ${r.effective.length} из ${a.permissions.length}
      <span class=${`badge ${r.builtin ? 'muted' : 'info'}`}>${r.builtin ? 'встроенная' : 'своя'} · пользователей ${r.users}</span></h3>
      <div data-role-summary>${rightsSummary(r.effective)}</div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:10px">
        <button class="btn btn-sm" data-role=${r.role} @click=${() => matrixModal({ title: `Права роли «${r.title}»`, grants: r.overrides,
          baseline: new Set(r.defaults), prefix: 'ar', url: `/api/access/roles/${r.role}`, ok: 'Права роли сохранены' })}>Изменить права роли</button>
        ${r.builtin ? nothing : html`<button class="btn btn-sm" data-role-set=${r.role} @click=${() => roleSettingsModal(r)}>Настройки роли</button>
        <button class="btn btn-sm btn-ghost" data-role-del=${r.role} style="color:var(--danger)" @click=${() => delRole(r)}>Удалить</button>`}</div></div>`)}
    <p class="hint">Права роли — базовые для всех пользователей с этой ролью. Изменения применяются сразу.</p>`;
}

function membersModal(g) {
  const a = state.access;
  openModal({ title: `Состав группы «${g.name}»`,
    body: html`<input type="search" id="agm-q" placeholder="Поиск" style="width:100%;margin-bottom:8px">
      <div style="max-height:50vh;overflow:auto">${a.users.map(u => html`<label class="v4-user-check" data-n=${(u.name + ' ' + u.username).toLowerCase()}>
        <input type="checkbox" value=${u.id} .checked=${g.members.includes(u.id)}> ${u.name} <small>${u.username} · ${roleTitle(u.role)}</small></label>`)}</div>`,
    footer: html`<button class="btn btn-ghost" data-cancel>Отмена</button><button class="btn btn-primary" data-save>Сохранить</button>`,
    onMount(m) {
      $('#agm-q', m).oninput = e => $$('.v4-user-check', m).forEach(l => { l.style.display = l.dataset.n.includes(e.target.value.toLowerCase()) ? '' : 'none'; });
      m.querySelector('[data-cancel]').onclick = closeModal;
      m.querySelector('[data-save]').onclick = async () => {
        const ids = $$('.v4-user-check input:checked', m).map(i => +i.value);
        try { await api(`/api/access/groups/${g.id}/members`, { method: 'PUT', body: { user_ids: ids } });
          closeModal(); toast('Состав сохранён', 'ok'); loadAccess(); } catch (e) { toast(e.message, 'err'); }
      };
    } });
}

function accessGroups() {
  const a = state.access;
  const userName = id => (a.users.find(u => u.id === id) || {}).name || id;
  const add = async () => {
    try { await api('/api/access/groups', { method: 'POST', body: { name: $('#ag-name').value, description: $('#ag-desc').value } });
      toast('Группа создана', 'ok'); loadAccess(); } catch (e) { toast(e.message, 'err'); }
  };
  const del = g => confirmDialog('Удалить группу?', 'Права группы перестанут действовать для её участников.',
    async () => { try { await api(`/api/access/groups/${g.id}`, { method: 'DELETE' }); closeModal(); loadAccess(); } catch (e) { toast(e.message, 'err'); } }, 'Удалить');
  return html`
    <div class="panel"><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end">
      <label class="field" style="margin:0;flex:1;min-width:200px"><span>Новая группа</span><input type="text" id="ag-name" placeholder="Например: Табельщики"></label>
      <label class="field" style="margin:0;flex:2;min-width:200px"><span>Описание</span><input type="text" id="ag-desc"></label>
      <button class="btn btn-primary" id="ag-add" @click=${add}>Создать</button></div></div>
    ${a.groups.length ? a.groups.map(g => html`<div class="panel">
      <h3 class="panel-title">${g.name} · участников ${g.members.length}</h3>
      ${g.description ? html`<p class="hint" style="margin-top:-6px">${g.description}</p>` : nothing}
      <div>${configuredRights(g.grants)}</div>
      <div class="v4-chips" style="margin-top:6px">${g.members.map(id => html`<span class="badge muted">${userName(id)}</span> `)}</div>
      <div style="display:flex;gap:8px;margin-top:10px">
        <button class="btn btn-sm" data-g-grants=${g.id} @click=${() => matrixModal({ title: `Права группы «${g.name}»`, grants: g.grants,
          baseline: null, prefix: 'ag', url: `/api/access/groups/${g.id}/grants`, ok: 'Права группы сохранены' })}>Права группы</button>
        <button class="btn btn-sm" data-g-members=${g.id} @click=${() => membersModal(g)}>Состав</button>
        <button class="btn btn-sm btn-ghost" data-g-del=${g.id} style="color:var(--danger)" @click=${() => del(g)}>Удалить</button></div></div>`)
      : html`<div class="panel"><div class="empty">Групп пока нет. Группа добавляет (или запрещает) права всем своим участникам.</div></div>`}`;
}

function accessUsers() {
  const a = state.access;
  const gname = id => (a.groups.find(g => g.id === id) || {}).name || id;
  const filter = e => $$('#ac-body tr[data-n]').forEach(tr => { tr.style.display = tr.dataset.n.includes(e.target.value.toLowerCase()) ? '' : 'none'; });
  return html`${state.user.role === 'admin' && !state.user.impersonated ? transferPanel(a) : nothing}
    <div class="panel"><input type="search" id="au-q" placeholder="Поиск по имени или логину" style="width:100%;max-width:360px" @input=${filter}></div>
    <div class="table-wrap" tabindex="0"><table class="data responsive"><thead><tr><th>Пользователь</th><th>Роль</th><th>Группы</th>
      <th>Индивидуально</th><th>Итого прав</th><th></th></tr></thead><tbody>
    ${a.users.map(u => html`<tr data-n=${(u.name + ' ' + u.username).toLowerCase()}>
      <td class="who" data-label="Пользователь">${u.name}<small>${u.username}${u.active ? '' : ' · отключён'}</small></td>
      <td data-label="Роль">${roleTitle(u.role)}</td>
      <td data-label="Группы">${u.groups.map(g => html`<span class="badge muted">${gname(g)}</span> `)}</td>
      <td data-label="Индивидуально">${configuredRights(u.grants)}</td>
      <td class="num" data-label="Итого">${u.effective.length}</td>
      <td><button class="btn btn-sm" data-u=${u.id} @click=${() => matrixModal({ title: `Индивидуальные права · ${u.name}`,
        subtitle: `Сейчас действует: ${u.effective.length} прав`, grants: u.grants, baseline: null, prefix: 'au',
        url: `/api/access/users/${u.id}/grants`, ok: 'Права пользователя сохранены',
        hint: '«По умолчанию» оставляет право, которое задают роль и группы.' })}>Права</button></td></tr>`)}</tbody></table></div>`;
}

function transferPanel(catalog) {
  let version = 0;
  const options = users => html`<option value="">Выберите пользователя</option>
    ${users.map(user => html`<option value=${user.id}>${user.name} (${user.username})</option>`)}`;
  const rights = catalog.permissions.filter(p => !p.admin_only && p.key !== 'access.manage' && can(p.key));
  const title = key => rights.find(p => p.key === key).title;
  const choices = event => {
    const form = event.currentTarget;
    if (event.target.name === 'confirmed') {
      $('#transfer-apply', form).disabled = Boolean($('[name=confirmed]:not(:checked)', form));
      return;
    }
    version++;
    render(nothing, $('.transfer-result', form));
    const source = catalog.users.find(u => u.id === Number(form.elements.source_id.value));
    if (event.target.name === 'source_id') {
      render(html`${rights.filter(p => source?.effective.includes(p.key)).map(p =>
        html`<label class="v4-user-check"><input type="checkbox" name="keys" value=${p.key} .checked=${false}>
          ${p.section} · ${p.title}</label>`)}`, $('.transfer-keys', form));
      $$('[name=keys]', form).forEach(input => { input.checked = false; });
    }
    $('#transfer-preview', form).disabled = !source || !form.elements.recipient_id.value ||
      Number(form.elements.recipient_id.value) === source.id || !$('[name=keys]:checked', form);
  };
  const describe = decisions => Object.entries(decisions).map(([scope, effect]) =>
    scope + (effect === 'allow' ? ' разрешает' : ' запрещает')).join(', ') || 'нет назначения';
  const show = async form => {
    const generation = ++version;
    const data = new FormData(form);
    const body = { source_id: Number(data.get('source_id')), recipient_id: Number(data.get('recipient_id')),
      action: data.get('action'), keys: data.getAll('keys') };
    const result = $('.transfer-result', form);
    const current = () => generation === version && form.isConnected;
    render(html`<p>Проверяем права…</p>`, result);
    try {
      const plan = await api('/api/access/transfers/preview', { method: 'POST', body });
      if (!current()) return;
      const apply = async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          await api('/api/access/transfers/apply', { method: 'POST', body: {
            ...body, revision: plan.revision, confirmed: new FormData(form).getAll('confirmed'),
          } });
          toast('Права обновлены', 'ok');
          if (current()) await loadAccess();
        } catch (error) {
          if (!current()) return;
          toast(error.message, 'warn');
          if (error.statusCode === 409) await show(form);
          else button.disabled = false;
        }
      };
      const status = (keys, key) => keys.includes(key) ? 'есть' : 'нет';
      const comparison = (side, key) => html`<p><b>${plan[side].name}</b> ·
        ${status(plan[side].effective, key)} → ${status(plan[side + '_effective'], key)}.
        До операции — ${describe(plan.origins[key][side])}.
        После — ${plan[side + '_after'][key] === 'deny' ? 'личный запрет' :
          plan[side + '_after'][key] === 'allow' ? 'личное разрешение' : 'по роли и группам'}.</p>`;
      render(html`<h3>Предпросмотр</h3>
        ${body.keys.map(key => html`<h4>${title(key)}</h4>${comparison('source', key)}${comparison('recipient', key)}`)}
        ${body.action === 'transfer' ? html`<p>Личный запрет действует до снятия, даже при изменении групп.</p>
          ${Object.entries(plan.remaining).map(([action, paths]) => html`<p>У источника остаётся доступ к
            ${action === 'board.read' ? 'просмотру шахматки' : action} через ${paths.join(', ')}.</p>`)}` : nothing}
        ${plan.confirmations.map(key => html`<label class="v4-user-check">
          <input type="checkbox" name="confirmed" value=${key}>Подтверждаю исключение из запрета ${key}</label>`)}
        <button type="button" class="btn btn-primary" id="transfer-apply"
          ?disabled=${plan.confirmations.length > 0} @click=${apply}>Применить</button>`, result);
    } catch (error) {
      if (current()) render(html`<p role="alert">${error.message}</p>`, result);
    }
  };
  return html`<details class="panel" open><summary>Копирование и передача прав</summary>
    <form @change=${choices} @submit=${event => { event.preventDefault(); show(event.currentTarget); }}>
      <label class="field"><span>Источник</span><select id="transfer-source" name="source_id" required>
        ${options(catalog.users)}</select></label>
      <label class="field"><span>Получатель</span><select id="transfer-recipient" name="recipient_id" required>
        ${options(catalog.users.filter(u => u.active && u.id !== state.user.id))}</select></label>
      <label class="field"><span>Действие</span><select id="transfer-action" name="action">
        <option value="copy">Копировать</option><option value="transfer">Передать</option></select></label>
      <div class="transfer-keys" style="max-height:32vh;overflow:auto"></div>
      <button class="btn" id="transfer-preview" disabled>Предпросмотр</button>
      <div class="transfer-result" aria-live="polite"></div>
    </form></details>`;
}
