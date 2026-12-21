/* Типы общие для всех версий. Категории и дерево меняются только в черновике. */
import { api, confirmDialog, dateRu, toast } from '../core.js';
import { html, nothing } from '../ui/html.js';

function kindsCard(snap, rerender, actions) {
  const { kinds } = snap;
  const used = new Set(snap.categories.map(c => c.kind_id));
  const suggested = ['Номера', 'Виллы', 'Апартаменты'].filter(title => !kinds.some(k => k.title.toLowerCase() === title.toLowerCase()));
  const write = async (path, method, body, message) => {
    try {
      await api('/api/stays/fund/kinds' + path, { method, body });
      if (message) toast(message);
      await rerender();
    } catch (e) { toast(e.message, 'err'); }
  };
  const remove = k => confirmDialog('Удалить вид?', 'Вид, который стоит у категории, удалить нельзя — только в архив.',
    () => write('/' + k.id, 'DELETE', undefined, 'Вид удалён'), 'Удалить');
  return html`<div class="card stack">
    <div class="between"><h2>Типы размещения</h2>
      <button class="primary" id="fund-kind-add" @click=${() => actions.kind(null)}>+ Тип</button>
    </div>
    <div class="row">${suggested.map(title => html`<button @click=${() =>
      write('', 'POST', { title, expanded: false, sort_order: 100 }, 'Вид сохранён')}>+ ${title}</button>`)}</div>
    ${kinds.map(k => html`<div class="between" data-fund-kind=${k.id}>
      <b>${k.title}${k.archived ? ' (архив)' : ''}</b>
      <div class="row">
        <button class="ghost" data-fund-kind-edit=${k.id} @click=${() => actions.kind(k)}>Изменить</button>
        <button class="ghost" data-fund-kind-arch=${k.id}
          @click=${() => write('/' + k.id + '/archive', 'PUT', { archived: !k.archived })}>
          ${k.archived ? 'Из архива' : 'В архив'}</button>
        <button class="mini red" data-fund-kind-del=${k.id} ?disabled=${used.has(k.id)}
          @click=${() => remove(k)}>Удалить</button>
      </div>
    </div>`)}
  </div>`;
}

export function fundDirectories(data, editing, rerender, actions) {
  const { snap, diff, draft } = data;
  const { categories, kinds } = snap;
  const marks = new Map(editing && diff ? diff.categories.map(change => [change.id, change]) : []);
  const since = draft ? dateRu(draft.valid_from).slice(0, 5) : '';
  const colors = ['#406481', '#b37741', '#447761', '#976388', '#7b813f'];
  const hasKind = kinds.some(k => !k.archived);
  return html`<div class="section stack"><h1>Типы и категории</h1>
      <p>Тип объединяет категории. Например, к типу «Номера» могут относиться «Стандарт» и «Люкс».
        Изменения типов действуют сразу во всех версиях.</p>
    </div>
    ${kindsCard(snap, rerender, actions)}
    <div class="card stack">
      <div class="between"><h2>Категории</h2>
        ${editing ? html`<button class="primary" id="fund-cat-add" ?disabled=${!hasKind}
          @click=${() => actions.category(null)}>+ Категория</button>` :
          actions.newDraft ? html`<button class="primary" data-start-category ?disabled=${!hasKind}
            @click=${() => actions.newDraft()}>+ Категория</button>` : nothing}
      </div>
      ${categories.length ? html`<div class="scroll" tabindex="0"><table>
        <thead><tr><th>Код</th><th>Название</th><th>Тип</th><th>Вес</th><th>Батлер</th><th></th></tr></thead>
        <tbody>${categories.map((c, i) => html`<tr data-fund-cat=${c.id}>
          <td><i class="dot" style=${'background:' + colors[i % colors.length]}></i>${c.code}
            ${actions.mark(marks.get(c.id), since, true)}</td>
          <td>${c.title}</td><td>${kinds.find(k => k.id === c.kind_id)?.title ?? '#' + c.kind_id}</td>
          <td>${c.weight}</td><td>${c.escorted ? 'Да' : 'Нет'}</td>
          <td>${editing ? html`<div class="row">
            <button class="ghost" data-fund-cat-edit=${c.id} @click=${() => actions.category(c)}>Изменить</button>
            <button class="mini red" data-fund-cat-retire=${c.id} @click=${() => actions.retireCategory(c)}>Вывести</button>
          </div>` : nothing}</td>
        </tr>`)}</tbody>
      </table></div>` : html`<p>${hasKind ? 'Добавьте хотя бы одну категорию для создания номеров.'
        : 'Сначала добавьте тип размещения выше.'}</p>`}
    </div>`;
}

export function fundTreeStep({ snap }, editing, rerender, actions) {
  const children = new Map();
  const names = new Map();
  const counts = new Map();
  for (const group of snap.groups) {
    const parent = group.parent_id ?? null;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(group);
    names.set(group.id, group.title);
  }
  for (const unit of snap.units) {
    for (const id of unit.path) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  let dragged = null;
  const over = e => {
    if (dragged === null) return;
    e.preventDefault();
    e.currentTarget.classList.add('drop');
  };
  const leave = e => e.currentTarget.classList.remove('drop');
  const drop = (parent, before) => async e => {
    leave(e);
    if (dragged === null) return;
    e.preventDefault();
    const id = dragged;
    dragged = null;
    if (id === parent || id === before) return rerender();
    try {
      await actions.move(snap, id, parent, before);
      await rerender();
      toast('Дерево изменено');
    } catch (error) {
      if (!actions.fail(error)) await rerender();
    }
  };
  const gap = (parent, before) => editing ? html`<div class="fund-gap" data-fund-gap=${parent ?? ''}
    data-fund-before=${before ?? ''} @dragover=${over} @dragleave=${leave} @drop=${drop(parent, before)}></div>` : nothing;
  const row = g => {
    const selected = actions.node === g.id;
    const depth = g.path.length - 1;
    return html`<div class="tree between" style=${'margin-left:' + Math.min(100, depth * 20) + 'px'}>
      <button class=${'fund-node stack ghost' + (selected ? ' active' : '')} data-fund-node=${g.id}
        style="align-items:flex-start;color:inherit;padding:0" @click=${() => actions.select(g.id)}
        draggable=${editing ? 'true' : nothing} @dragstart=${e => {
          if (!editing) return;
          dragged = g.id;
          if (e.dataTransfer) {
            e.dataTransfer.effectAllowed = 'move';
            e.dataTransfer.setData('text/plain', String(g.id));
          }
        }} @dragend=${() => { dragged = null; }}
        @dragover=${over} @dragleave=${leave} @drop=${drop(g.id)}>
        <b>${depth ? '↳ ' : ''}${g.title}</b>
        <small>${g.path.map(id => names.get(id)).join(' / ')} · номеров ${counts.get(g.id) ?? 0}${g.escorted ? ' · с батлером' : ''}</small>
      </button>
      ${editing ? html`<div class="row">
        <button class="mini" aria-label="Добавить вложенный узел" data-add-inside=${g.id} @click=${() => actions.group(null, g.id)}>+ Внутри</button>
        <button class="ghost" data-add-rooms=${g.id} @click=${() => actions.rooms(g.id)}>Номера</button>
        <button class="ghost" id=${selected ? 'fund-node-edit' : nothing} data-edit-node=${g.id}
          @click=${() => actions.group(g)}>Изменить</button>
        <button class="mini red" id=${selected ? 'fund-node-retire' : nothing} data-retire-node=${g.id}
          @click=${() => actions.retireNode(g.id)}>Вывести</button>
      </div>` : nothing}
    </div>`;
  };
  function branch(parent) {
    const nodes = children.get(parent);
    if (!nodes) return nothing;
    return html`${nodes.map(g => html`${gap(parent, g.id)}${row(g)}${branch(g.id)}`)}${gap(parent, null)}`;
  }
  return html`<section id="fund-tree-step" class="stack">
    <div class="section stack"><h1>Структура отеля</h1>
      <p>Создайте корпуса, затем добавьте крылья или секции внутри них. Этаж можно указать непосредственно у номера.</p>
    </div>
    <div class="card stack">
      <div class="between">
        <h2><button class="fund-node ghost" style="color:inherit;padding:0" data-fund-node="" @click=${() => actions.select(null)}
          @dragover=${over} @dragleave=${leave} @drop=${drop(null)}>Весь отель</button></h2>
        ${editing ? html`<button id="fund-node-add" class="primary" @click=${() => actions.group(null, actions.node)}>+ Раздел</button>` :
          actions.newDraft ? html`<button data-start-section class="primary" @click=${() => actions.newDraft()}>+ Раздел</button>` : nothing}
      </div>
      ${snap.groups.length ? html`<div class="fund-tree">${branch(null)}</div>` :
        html`<div class="empty"><h2>Пока нет разделов</h2>
          <p>Для единственного корпуса можно пропустить этот шаг. Для сложной схемы начните с корпуса или территории вилл.</p>
          ${editing ? html`<button @click=${() => actions.group(null, null)}>Добавить первый корпус</button>` : nothing}
        </div>`}
      ${editing && snap.groups.length ? html`<small>Перетащите раздел на другой, чтобы вложить его, или между соседними разделами, чтобы изменить порядок.</small>` : nothing}
    </div>
  </section>`;
}
