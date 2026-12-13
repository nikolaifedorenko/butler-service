/* Раздел «Настройки»: экран «Обзор».
   Оболочка, черновик версии справочников и общие помощники — в settings.js.
   Модуль на lit-html (ADR-0013, раздел 7). */
'use strict';

import { can } from '../app.js';
import { registerModule } from '../registry.js';
import { api, closeModal, dateRu, openModal, toast } from '../core.js';
import { html, mount, nothing, render } from '../ui/html.js';
import { settingsCodeModal, settingsWindowModal } from './settings_codes.js';
import { settingsResolverModal, settingsWizard } from './settings_pay.js';
import {
  settingsDiffModal, settingsDraftBarView, settingsEngine, settingsGo, settingsHeadView,
  settingsHealth, settingsHealthBannerView, settingsPanelView, settingsUI,
} from './settings.js';

const stamp = ts => (ts || '').replace('T', ' ').slice(0, 19);

registerModule({ screens: { overview: { render: settingsScreenOverview, icon: 'home' } } });

/* ══════════════════════════════════════════════════════════════════════
   ЭКРАН «ОБЗОР» — паспорт объекта: что действует, здорово ли, что вступит в силу
   ══════════════════════════════════════════════════════════════════════ */
async function settingsScreenOverview(host) {
  const [health] = await Promise.all([settingsHealth(), settingsEngine()]);
  const v = health?.version || {};
  const upcoming = health?.upcoming || [];
  const recent = health?.recent || [];
  const go = id => () => settingsGo(id);

  render(html`
    ${settingsHeadView('Обзор', 'Действующие настройки и предстоящие изменения.')}
    ${settingsHealthBannerView(health)}
    ${settingsPanelView('Правила расчёта', html`
      <p class="hint">${v.id ? `Действуют с ${dateRu(v.valid_from)}` : 'Действуют настройки по умолчанию.'}</p>
      <div class="sb-line">
        <button class="btn btn-sm btn-primary" id="ov-calc" @click=${go('calc')}>${can('settings.edit') ? 'Настроить расчёт' : 'Посмотреть расчёт'}</button>
        <button class="btn btn-sm" id="ov-versions" @click=${() => settingsVersionsModal()}>История версий</button>
        <button class="btn btn-sm btn-ghost" id="ov-compare" @click=${() => settingsCompareWithPrevious()}>Сравнить с предыдущей</button>
      </div>`)}
    <div class="grid-2">
      ${settingsPanelView('Вступит в силу', upcoming.length
        ? upcoming.map(u => html`<div class="kv"><span class="k">${dateRu(u.date)} · ${u.kind === 'version' ? 'справочники' : 'правило'}</span>
            <span class="v" style="text-align:left;font-weight:600">${u.text}
              <button class="btn btn-sm btn-ghost" data-go=${u.screen} @click=${go(u.screen)}>открыть</button></span></div>`)
        : html`<p class="hint" style="margin:0">Запланированных изменений нет.</p>`)}
      ${settingsPanelView('Изменения за 30 дней', recent.length
        ? html`${recent.map(r => html`<div class="kv"><span class="k">${stamp(r.ts)} · ${r.actor || '—'}</span>
            <span class="v" style="text-align:left;font-weight:600">${r.title || "Изменение настроек"}</span></div>`)}
          ${can('audit.view') ? html`<button class="btn btn-sm btn-ghost" data-go="audit" @click=${go('audit')}>Весь журнал аудита →</button>` : nothing}`
        : html`<p class="hint" style="margin:0">За последние 30 дней настройки не менялись.</p>`)}
    </div>
    ${settingsPanelView('Быстрые действия', html`
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${can('settings.edit') ? html`<button class="btn btn-sm" id="ov-wizard" @click=${() => settingsWizard()}>+ Переопределение правила</button>` : nothing}
        <button class="btn btn-sm" id="ov-resolve" @click=${() => settingsResolverModal()}>Проверить значение для дня</button>
        ${can('settings.edit') ? html`<button class="btn btn-sm" id="ov-code" @click=${() => settingsCodeModal(null)}>+ Код Табеля</button>` : nothing}
        ${can('settings.edit') ? html`<button class="btn btn-sm" id="ov-window" @click=${() => settingsWindowModal(null)}>+ Значение и окно</button>` : nothing}
        <button class="btn btn-sm" data-go="calendar" @click=${go('calendar')}>Календарь правил</button>
        <button class="btn btn-sm btn-ghost" data-go="shifts" @click=${go('shifts')}>Словарь смен</button>
      </div>`)}
    ${settingsDraftBarView()}`, mount(host));
}

async function settingsCompareWithPrevious() {
  const engine = await settingsEngine();
  const versions = engine?.versions || [];
  const current = versions.find(v => v.id === engine?.active?.id);
  const idx = versions.findIndex(v => v.id === current?.id);
  const prev = versions[idx + 1];
  if (!prev) return toast('Предыдущей версии нет — сравнивать не с чем', 'warn');
  try {
    const old = await api(`/api/engine-settings?version_id=${prev.id}`, { silent: true });
    settingsDiffModal(old.active.payload, engine.active.payload,
      `Публикации от ${stamp(prev.created_at)} и ${stamp(current?.created_at)}`);
  } catch (e) { toast(e.message, 'err'); }
}

/* окно «payload версии»: общее для «Обзора» и «Системы» */
export async function settingsPayloadModal(v) {
  try {
    const d = await api(`/api/engine-settings?version_id=${v.id}`, { silent: true });
    openModal({ title: `Справочники с ${dateRu(v.valid_from)}`, wide: true,
      subtitle: `действует с ${dateRu(v.valid_from)}${v.note ? ` · ${v.note}` : ''}`,
      body: html`<pre style="max-height:60vh;overflow:auto;background:var(--surface-1);border:1px solid var(--line);
        border-radius:6px;padding:12px;font-size:12px">${JSON.stringify(d.active.payload, null, 2)}</pre>`,
      footer: html`<button class="btn btn-primary" data-ok>Закрыть</button>`,
      onMount(mm) { mm.querySelector('[data-ok]').onclick = closeModal; } });
  } catch (e) { toast(e.message, 'err'); }
}

export function settingsVersionsModal() {
  const versions = settingsUI.engine?.versions || [];
  const activeId = settingsUI.engine?.active?.id;
  openModal({
    title: 'История версий справочников', wide: true,
    subtitle: 'Справочники применяются по дате начала расчётного периода.',
    body: versions.length ? html`<div class="table-wrap" tabindex="0"><table class="data"><thead><tr>
        <th>Действует с</th><th>Комментарий</th><th>Кто</th><th>Создана</th><th></th>
      </tr></thead><tbody>${versions.map(v => html`<tr style=${v.id === activeId ? 'background:var(--surface-3)' : nothing}>
        <td>${dateRu(v.valid_from)}${v.id === activeId ? html` <span class="badge ok">действует</span>` : nothing}</td><td>${v.note || '—'}</td>
        <td>${v.created_by || '—'}</td><td>${stamp(v.created_at)}</td>
        <td class="num"><button class="btn btn-sm btn-ghost" data-ver=${v.id} @click=${() => settingsPayloadModal(v)}>Открыть справочники</button></td>
      </tr>`)}</tbody></table></div>`
      : html`<p class="hint">Версий нет: расчёт идёт по справочникам по умолчанию.</p>`,
    footer: html`<button class="btn btn-primary" data-ok>Закрыть</button>`,
    onMount(m) { m.querySelector('[data-ok]').onclick = closeModal; },
  });
}
