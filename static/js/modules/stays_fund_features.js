/* Общий справочник групп и флагов сохраняется сразу, независимо от черновика. */
import { $, api, closeModal, openModal, toast } from '../core.js';
import { html, nothing } from '../ui/html.js';
import { checkField, fieldRow, selectField, textInput } from '../ui/form.js';

const base = '/api/stays/fund';
const swatch = item => html`<span class="stays-swatch" style=${'background:' + item.color}></span>`;

export function openFundFeatures(snapshot, onSaved) {
  const { flags, flag_groups: groups = [] } = snapshot;
  const write = async (path, method, body, notice) => {
    try {
      await api(base + path, { method, body });
      closeModal();
      toast(notice);
      await onSaved();
    } catch (e) { toast(e.message, 'err'); }
  };
  const form = (group, item) => {
    const prefix = group ? 'fg' : 'ff';
    const path = group ? '/flag-groups' : '/flags';
    const title = group ? 'Группа' : 'Флаг';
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
      title: item ? `${title} «${item.title}»` : group ? 'Новая группа' : 'Новый флаг',
      body: html`
        ${fieldRow('Название', textInput(prefix + '-title', item?.title))}
        ${group ? fieldRow('Символ', textInput('fg-symbol', item?.symbol)) :
          fieldRow('Группа', selectField('ff-group', [['', 'Без группы'], ...groups.map(g => [g.id, g.title])], item?.group_id ?? ''))}
        ${fieldRow('Цвет', textInput(prefix + '-color', item?.color || '#3b6fd8', 'color'))}
        ${fieldRow('Порядок', textInput(prefix + '-sort', item?.sort_order ?? 100, 'number'))}
        ${group ? html`<div class="check-list">
          ${checkField('fg-multiple', 'Можно выбрать несколько', item?.multiple ?? true)}
          ${checkField('fg-required', 'Выбор обязателен для каждого объекта', item?.required)}
          ${checkField('fg-show', 'Показывать в списке объектов', item?.show ?? true)}
        </div>` : nothing}`,
      footer: html`<button class="btn btn-ghost" data-close @click=${closeModal}>Отмена</button>
        <button class="btn btn-primary" data-save @click=${save}>Сохранить</button>`,
    });
  };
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
              @click=${() => write('/flag-groups/' + g.id, 'DELETE', undefined, 'Группа удалена')}>Удалить</button></div>
        </div>`)}</div>
      <div class="sp-head">Флаги объектов</div>
      <div class="check-list">${flags.length ? flags.map(f => html`
        <div class="rule-row" style="grid-template-columns:1fr auto">
          <div class="lbl">${swatch(f)} ${f.title} <small class="muted">#${f.id}</small>
            ${f.archived ? html`<span class="badge muted">архив</span>` : nothing}
            <div class="muted">${groups.find(g => g.id === f.group_id)?.title ?? 'Без группы'}</div></div>
          <div><button class="btn btn-sm btn-ghost" data-ff-edit=${f.id} @click=${() => form(false, f)}>Изменить</button>
            <button class="btn btn-sm btn-ghost" data-ff-arch=${f.id}
              @click=${() => write('/flags/' + f.id + '/archive', 'PUT', { archived: !f.archived }, 'Флаг сохранён')}>
              ${f.archived ? 'Из архива' : 'В архив'}</button>
            <button class="btn btn-sm btn-ghost" data-ff-del=${f.id}
              @click=${() => write('/flags/' + f.id, 'DELETE', undefined, 'Флаг удалён')}>Удалить</button></div>
        </div>`) : html`<div class="empty">Флагов пока нет</div>`}</div>`,
    footer: html`<button class="btn btn-ghost" data-close @click=${closeModal}>Закрыть</button>
      <button class="btn" id="fg-add" @click=${() => form(true, null)}>+ Группа</button>
      <button class="btn btn-primary" id="ff-add" @click=${() => form(false, null)}>+ Флаг</button>`,
  });
}
