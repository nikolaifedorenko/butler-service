/* Общие подписи, форматы и календарные расчёты шахматки и гостей. */
'use strict';

import { todayISO } from '../core.js';

export const STAYS_ROLE = { main: 'главный', guest: 'проживает' };
const GUEST_PREFERENCE_LABELS = new Map([['allergy', 'Аллергия'], ['food', 'Питание'], ['habits', 'Привычки']]);
export const guestPreferenceLabel = key => GUEST_PREFERENCE_LABELS.get(key) || key;
export const STAYS_STATUS = { tentative: 'предварительная', confirmed: 'подтверждена', in_house: 'заселён',
  checked_out: 'выехал', cancelled: 'отменена', no_show: 'не заехал' };

export const STAYS_COMPANION = { security: 'охрана', driver: 'водитель', nanny: 'няня', pet: 'животное', other: 'другое' };
/* кем выбранный гость приходится открытому; семейные связи — «родитель» (parent), «супруг»
   (spouse, former — бывшие) и «партнёр» (partner, гражданский союз, несколько действующих
   допустимо): их подписи нужны предпросмотру объединения, правятся они в дереве
   (stays_family.js), остальное родство вычисляет сервер (§4) */
export const STAYS_LINK = { spouse: 'супруг(а)', spouse_former: 'бывший(ая) супруг(а)', partner: 'партнёр',
  partner_former: 'бывший партнёр', parent: 'ребёнок',
  relative: 'родственник', assistant: 'ассистент', security: 'охрана', driver: 'водитель', nanny: 'няня',
  colleague: 'коллега', other: 'другое' };
export const STAYS_GENDER = { '': 'не указан', m: 'мужской', f: 'женский' };

/* «Особый гость» — ◆ у имени; VIP-код брони — рядом с главным гостем (правила сопровождения §6) */
export const STAYS_SPECIAL_MARK = '◆ ';
export const STAYS_ESCORT_MODE = { rules: 'по правилам', required: 'требуется', declined: 'не требуется (гость отказался)' };

/* PoC §5.1: ordinal как в Python date.toordinal() — клиент и сервер считают позиции одинаково */
export function staysOrdinal(y, m, d) { return Math.round(Date.UTC(y, m - 1, d) / 86400000) + 719163; }
export function staysPos(iso, half) { const [y, m, d] = iso.split('-').map(Number); return staysOrdinal(y, m, d) * 2 + half; }
export function staysAddDays(iso, n) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
/* «сегодня» — по часам объекта (APP_TZ сервера), как Табель: todayISO() из core.js */
export function staysToday() { return todayISO(); }

/* вес места/нагрузка: один знак, запятая («5,5») */
export function staysWeight(n) { return Number(n).toFixed(1).replace('.', ','); }

/* цвет в style — только #RGB / #RRGGBB(AA): иначе текст цвета дописал бы CSS в атрибут */
export function staysColor(c) { return /^#[0-9a-f]{3,8}$/i.test(c || '') ? c : '#999'; }

/* «4003 → 4103 с 15.11» — смена обозначения и категории внутри месяца (§6) */
export function staysRowChanges(u, cats) {
  const ddmm = iso => `${iso.slice(8)}.${iso.slice(5, 7)}`;
  const chain = (items, name) => items.length > 1
    ? items.map((x, i) => (i ? ` → ${name(x)} с ${ddmm(x.from)}` : name(x))).join('') : '';
  return [chain(u.labels, x => x.label), chain(u.categories, x => x.code ?? cats[x.category_id]?.code ?? '#' + x.category_id)]
    .filter(Boolean).join(' · ');
}
