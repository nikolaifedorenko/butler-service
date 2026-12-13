/* Раздел «Настройки»: экран «Смены и отсутствия».
   Оболочка, черновик версии справочников и общие помощники — в settings.js.
   Модуль на lit-html (ADR-0013, раздел 7). */
'use strict';

import { can } from '../app.js';
import { registerModule } from '../registry.js';
import {
  api, authContextIsCurrent, authContextSnapshot, confirmDialog, cssColor, dateRu, hours, state, textOn, toast,
} from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { shiftModal } from './dicts.js';
import {
  settingsGo, settingsHeadView, settingsPanelView, settingsRefresh, settingsRenderNav, settingsRenderScreen, settingsUI,
} from './settings.js';

registerModule({ screens: { shifts: { render: settingsScreenShifts, icon: 'shift' } } });

/* ══════════════════════════════════════════════════════════════════════
   ЭКРАН «СМЕНЫ И ОТСУТСТВИЯ» — словарь Графика (shift_types + ревизии).
   Это инструмент ввода, НЕ расчёт: норм расчёта здесь нет (план, ред. 3, §3.4б).
   ══════════════════════════════════════════════════════════════════════ */
async function settingsScreenShifts(host) {
  const auth = authContextSnapshot();
  let shiftList = [];
  let loadError = null;
  try {
    shiftList = await api('/api/shift-types?include_archived=true', { silent: true });
  } catch (e) {
    loadError = e;
  }
  if (!host.isConnected || !authContextIsCurrent(auth)) return;
  if (!loadError) {
    state.shiftTypes = shiftList.filter(s => !s.archived);
    settingsRenderNav();
  }
  renderShiftList(host, shiftList, loadError);
}

function renderShiftList(host, shiftList, loadError) {
  const edit = can('settings.edit');
  const tab = settingsUI.shiftTab;
  const lists = {
    work: shiftList.filter(s => !s.archived && s.kind === 'work'),
    absence: shiftList.filter(s => !s.archived && s.kind !== 'work'),
    archived: shiftList.filter(s => s.archived),
  };
  const shown = lists[tab];

  const archive = sh => confirmDialog('Архивировать смену?',
    `«${sh?.name || ''}» исчезнет из словаря для НОВЫХ назначений, но все прошлые графики и табели продолжат считаться по этой смене — история не сломается. Смену можно вернуть из архива.`,
    async () => {
      try {
        await api(`/api/shift-types/${sh.id}`, { method: 'DELETE' });
        toast('Смена перенесена в архив', 'ok');
        await settingsRefresh();
      } catch (e) { toast(e.message, 'err'); }
    }, 'В архив');
  const restore = async s => {
    try {
      await api(`/api/shift-types/${s.id}/restore`, { method: 'POST' });
      toast('Смена возвращена в словарь', 'ok');
      await settingsRefresh();
    } catch (e) { toast(e.message, 'err'); }
  };
  const setTab = t => () => { settingsUI.shiftTab = t; renderShiftList(host, shiftList, loadError); };
  const tabButton = (id, label) => html`
    <button data-stab=${id} class=${tab === id ? 'active' : ''} aria-pressed=${tab === id} @click=${setTab(id)}>
      ${label}${loadError ? '' : ` · ${lists[id].length}`}
    </button>`;
  const row = s => {
    const color = cssColor(s.color, '#6b7280');
    return html`<tr style=${s.archived ? 'opacity:.62' : nothing}>
        <td data-label="Код"><span class="shift-pill" style=${`background:${color};color:${textOn(color)}`}>${s.code}</span></td>
        <td data-label="Название">${s.name}</td>
        <td class="num" data-label="Время">${s.kind === 'work'
          ? html`${s.start_time}–${s.end_time}${s.overnight ? html` <span class="badge info">через полночь</span>` : nothing}` : '—'}</td>
        <td class="num" data-label="Часов">${s.kind === 'work' ? hours(s.planned_hours) : '—'}</td>
        <td data-label="Признаки">${s.kind === 'work' ? html`<span class="badge ok">смена</span>` : html`<span class="badge muted">отсутствие</span>`}
          ${s.kind !== 'work' && s.doc_type ? html`<span class="badge info" title="Из ячейки Графика печатается заявление">заявление</span>` : nothing}
          ${s.kind !== 'work' && (s.punch_in_allowed === false || s.punch_out_allowed === false)
            ? html`<span class="badge warn" title="Отмечаться во время этого отсутствия нельзя">без отметок</span>` : nothing}
          ${s.archived ? html`<span class="badge muted" title=${`В архиве${s.archived_at ? ' с ' + dateRu(s.archived_at) : ''}`}>архив</span>` : nothing}
          ${s.revisions ? html`<span class="badge" title="История правок словаря: значения смены менялись, прежние сохранены">${s.revisions} изм.</span>` : nothing}</td>
        <td class="num" style="white-space:nowrap">
          ${edit ? html`<button class="btn btn-sm btn-ghost" data-shift=${s.id} @click=${() => shiftModal(s)}>Изменить</button>
          ${s.archived ? html`<button class="btn btn-sm" data-restore=${s.id} @click=${() => restore(s)}>Вернуть</button>`
            : html`<button class="btn btn-sm btn-ghost" data-archive=${s.id} title="Убрать из словаря: прошлые графики продолжат считаться по этой смене" @click=${() => archive(s)}>В архив</button>`}` : nothing}
        </td></tr>`;
  };
  render(html`
    ${settingsHeadView('Смены и отсутствия',
      'Словарь ячеек Графика: рабочие смены любого времени и виды отсутствий. На расчёт влияет косвенно — через код Табеля и флаги. Нормы расчёта — на экране «Коды Табеля».',
      html`<button class="btn btn-sm btn-ghost" data-go="codes" @click=${() => settingsGo('codes')}>Коды Табеля ↗</button>
       ${edit ? html`<button class="btn btn-sm btn-primary" id="sh-add" @click=${() => shiftModal(null)}>+ Новая смена / отсутствие</button>` : nothing}`)}
    <div class="tabs">
      ${tabButton('work', 'Смены')}${tabButton('absence', 'Отсутствия')}${tabButton('archived', 'Архив')}
    </div>
    ${settingsPanelView('', html`
      <div class="table-wrap" tabindex="0" style="max-height:none"><table class="data responsive"><thead><tr>
        <th>Код</th><th>Название</th><th>Время</th><th class="num">Часов</th><th>Признаки</th><th></th>
      </tr></thead><tbody>
      ${loadError ? html`<tr><td colspan="6" class="empty">
        <p role="alert">Не удалось загрузить словарь смен. <span>${loadError.message}</span></p>
        <button class="btn btn-sm" @click=${() => settingsRenderScreen()}>Повторить</button>
      </td></tr>` : shown.length ? shown.map(row) : html`<tr><td colspan="6" class="empty">Пусто</td></tr>`}
      </tbody></table></div>
      ${edit ? html`<div style="margin-top:12px">
        <button class="btn btn-sm" id="sh-new" @click=${() => shiftModal(null)}>+ Новая смена / часы (например 08:00–17:00)</button>
      </div>` : nothing}
      <p class="hint">«Удаление» смены = архив: она исчезает из новых назначений, но прошлые графики и табели
        продолжают считаться по ней. Изменение времени создаёт новую ревизию словаря: отработанные дни остаются
        посчитанными по ПРЕЖНИМ часам, дата вступления указывается в редакторе смены.</p>`)}
    ${settingsPanelView('Как связаны Табель и График', html`
      <p class="hint" style="margin:-4px 0 0">Справочники независимы: Табель заполняется
        из циклов по рабочему окну сотрудника, план смен
        по умолчанию копирует смены Табеля с цветом кода. Словарь смен отвечает только
        за добавляемые вручную смены и системное отсутствие «Отпросился (выходной за часы)».
        Ручная смена Графика не меняет часы Табеля: Табель — первичный документ.</p>`)}`, mount(host));
}
