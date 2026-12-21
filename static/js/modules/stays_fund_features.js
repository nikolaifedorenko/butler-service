/* Общий справочник групп и флагов сохраняется сразу, независимо от черновика. */
import { $, api, closeModal, openModal, toast } from '../core.js';
import { html, nothing } from '../ui/html.js';
import { checkField, fieldRow, selectField, textInput } from '../ui/form.js';

const base = '/api/stays/fund';
const swatch = item => html`<span class="stays-swatch" style=${'background:' + item.color}></span>`;

function featureActions(snapshot, onSaved) {
  const { flag_groups: groups = [] } = snapshot;
  const write = async (path, method, body, notice) => {
    try {
      await api(base + path, { method, body });
      closeModal();
      toast(notice);
      await onSaved();
    } catch (e) { toast(e.message, 'err'); }
  };
  const removeGroup = g => write('/flag-groups/' + g.id, 'DELETE', undefined, 'Группа удалена');
  const flagActions = f => html`
    <button class="btn btn-sm btn-ghost" data-ff-arch=${f.id}
      @click=${() => write('/flags/' + f.id + '/archive', 'PUT', { archived: !f.archived }, 'Флаг сохранён')}>
      ${f.archived ? 'Из архива' : 'В архив'}</button>
    <button class="btn btn-sm btn-ghost" data-ff-del=${f.id}
      @click=${() => write('/flags/' + f.id, 'DELETE', undefined, 'Флаг удалён')}>Удалить</button>`;
  const form = (group, item, groupId = null) => {
    const prefix = group ? 'fg' : 'ff';
    const path = group ? '/flag-groups' : '/flags';
    const title = group ? 'Группа' : 'Особенность';
    const save = () => {
      const input = name => $(`#${prefix}-${name}`);
      const body = { title: input('title').value, color: input('color').value, sort_order: Number(input('sort').value) };
      if (group) {
        body.symbol = input('symbol').value;
        body.required = input('required').checked;
        body.multiple = input('multiple').checked;
        body.show = input('show').checked;
      } else {
        const selected = Number(input('group').value) || null;
        if (selected !== (item?.group_id ?? null)) body.group_id = selected;
      }
      return write(item ? path + '/' + item.id : path, item ? 'PUT' : 'POST', body,
        group ? 'Группа сохранена' : 'Флаг сохранён');
    };
    openModal({
      title: item ? `${title} «${item.title}»` : group ? 'Создать группу' : 'Добавить особенность',
      subtitle: 'Изменения справочника действуют сразу во всех версиях.',
      body: html`
        ${fieldRow('Название', textInput(prefix + '-title', item?.title))}
        ${group ? fieldRow('Символ', textInput('fg-symbol', item?.symbol ?? '◇')) :
          fieldRow('Группа', selectField('ff-group', [['', 'Без группы'], ...groups.map(g => [g.id, g.title])], item?.group_id ?? groupId ?? ''))}
        ${fieldRow('Цвет', textInput(prefix + '-color', item?.color || '#3b6fd8', 'color'))}
        ${fieldRow('Порядок', textInput(prefix + '-sort', item?.sort_order ?? 100, 'number'))}
        ${group ? html`<div class="check-list">
          ${checkField('fg-multiple', 'Можно выбрать несколько', item?.multiple ?? true)}
          ${checkField('fg-required', 'Выбор обязателен для каждого объекта', item?.required)}
          ${checkField('fg-show', 'Показывать в списке объектов', item?.show ?? true)}
        </div>` : nothing}`,
      footer: html`${!group && item ? flagActions(item) : nothing}
        <button class="btn btn-ghost" data-close @click=${closeModal}>Отмена</button>
        <button class="btn btn-primary" data-save @click=${save}>Сохранить</button>`,
    });
  };
  return { form, flagActions, removeGroup };
}

export function openFundFeatures(snapshot, onSaved) {
  const { flags, flag_groups: groups = [] } = snapshot;
  const { form, flagActions, removeGroup } = featureActions(snapshot, onSaved);
  openModal({
    title: 'Особенности объектов',
    subtitle: 'Справочник меняется сразу. Правила выбора проверяются при публикации.',
    body: html`<div class="sp-head">Группы</div>
      <div class="check-list">${groups.map(g => html`
        <div class="rule-row" style="grid-template-columns:1fr auto">
          <div class="lbl">${swatch(g)} ${g.symbol} ${g.title}
            <div class="muted">${g.multiple ? 'Несколько' : 'Один вариант'} · ${g.required ? 'обязательно' : 'по желанию'}
              · ${g.show ? 'видно в списке' : 'скрыто в списке'}</div></div>
          <div><button class="btn btn-sm btn-ghost" data-fg-edit=${g.id} @click=${() => form(true, g)}>Изменить</button>
            <button class="btn btn-sm btn-ghost" data-fg-del=${g.id}
              @click=${() => removeGroup(g)}>Удалить</button></div>
        </div>`)}</div>
      <div class="sp-head">Флаги объектов</div>
      <div class="check-list">${flags.length ? flags.map(f => html`
        <div class="rule-row" style="grid-template-columns:1fr auto">
          <div class="lbl">${swatch(f)} ${f.title} <small class="muted">#${f.id}</small>
            ${f.archived ? html`<span class="badge muted">архив</span>` : nothing}
            <div class="muted">${groups.find(g => g.id === f.group_id)?.title ?? 'Без группы'}</div></div>
          <div><button class="btn btn-sm btn-ghost" data-ff-edit=${f.id} @click=${() => form(false, f)}>Изменить</button>
            ${flagActions(f)}</div>
        </div>`) : html`<div class="empty">Флагов пока нет</div>`}</div>`,
    footer: html`<button class="btn btn-ghost" data-close @click=${closeModal}>Закрыть</button>
      <button class="btn" id="fg-add" @click=${() => form(true, null)}>+ Группа</button>
      <button class="btn btn-primary" id="ff-add" @click=${() => form(false, null)}>+ Флаг</button>`,
  });
}

export function fundFeatureStep({ snap }, _editing, rerender) {
  const { form, removeGroup } = featureActions(snap, rerender);
  const groups = snap.flag_groups ?? [];
  const ungrouped = !groups.length || snap.flags.some(f => f.group_id == null);
  const counts = new Map();
  for (const unit of snap.units) {
    for (const id of unit.flags) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  const card = group => {
    const id = group?.id ?? null;
    const flags = snap.flags.filter(f => (f.group_id ?? null) === id);
    return html`<div class="card stack" data-feature-group=${id ?? ''}>
      <div class="between">
        <h2><i class="dot" style=${'background:' + (group?.color ?? '#696146')}></i>${group ? `${group.symbol} ${group.title}` : '◇ Без группы'}</h2>
        ${group ? html`<div class="row">
          <button class="ghost" data-fg-edit=${id} @click=${() => form(true, group)}>Настроить</button>
          ${flags.length ? nothing : html`<button class="ghost red" data-fg-del=${id}
            @click=${() => removeGroup(group)}>Удалить</button>`}
        </div>` : nothing}
      </div>
      ${group ? html`<small>${group.multiple ? 'Несколько значений' : 'Одно значение'} · ${group.required ? 'обязательно' : 'по желанию'} · ${group.show ? 'видно на карточках' : 'скрыто на карточках'}</small>` :
      html`<small>Несколько значений · по желанию · видно на карточках</small>`}
      <div class="row">
        ${flags.map(f => html`<button class="mini" data-ff-edit=${f.id} @click=${() => form(false, f)}>
          ${f.title}${f.archived ? ' (архив)' : ''} <small>${counts.get(f.id) ?? 0}</small></button>`)}
        <button class="mini active" data-new-feature=${id ?? ''} @click=${() => form(false, null, id)}>+ Особенность</button>
      </div>
    </div>`;
  };
  return html`<section class="stack" id="fund-feature-step">
    <div class="section stack"><h1>Особенности</h1>
      <p>Нажмите на особенность, чтобы переименовать её во всех номерах. Порядок и правила выбора задаются для каждой группы.
        Изменения справочника действуют сразу.</p>
    </div>
    <div class="between"><h2>Группы · ${groups.length}</h2>
      <button class="primary" data-new-group @click=${() => form(true, null)}>+ Группа</button>
    </div>
    ${groups.map(card)}
    ${ungrouped ? card(null) : nothing}
  </section>`;
}
