/* Состояние разделов и кэш фонда. При смене пользователя сохраняем ссылки на объекты вкладок. */
'use strict';

import { api, authContextIsCurrent, authContextSnapshot, state } from '../core.js';
import { staysToday } from './stays_values.js';

/* месяц видов — общий state.year / state.month (как Табель и График, §6); фильтры — одна
   панель на все виды (§7); collapsed — разделы дерева, свёрнутые / развёрнутые пользователем */
export const staysState = {
  tab: 'units', filters: staysEmptyFilters(),
  nextDayBoard: false, shortcutReturn: null, familyReturnFocus: null,
  sort: { by: 'tree', dir: 'asc', grouped: true }, collapsed: {},
  ocOpen: {}, ocMode: 'pct', focusDay: null,
};
export function staysEmptyFilters() {
  return { group_ids: [], category_ids: [], flag_ids: [], kind_ids: [], escorted: false, special: false, vip_code_ids: [], q: '' };
}

export const boardState = { day: null, tab: 'arrivals' };   // месяц — общий state; фильтры — staysState.filters

export const mineState = { tab: 'today', q: '' };

export function staysBookEmpty() {
  return { custom: false, first: '', last: '', mode: 'stay', statuses: [], label_ids: [],
    unassigned: false, with_warnings: false, sort: 'check_in', dir: 'asc' };
}
export const staysBook = staysBookEmpty();

export function staysBlockEmpty() {
  return { mode: 'month', first: '', last: '', category_ids: [], short_only: false, q: '', sort: 'start', dir: 'asc' };
}
export const staysBlock = staysBlockEmpty();

export function staysOooEmpty() { return { mode: 'month', first: '', last: '', q: '', sort: 'start', dir: 'asc' }; }
export const staysOoo = staysOooEmpty();

/* границы общего месяца разделов */
export function staysMonthRange() {
  const mm = String(state.month).padStart(2, '0');
  const days = new Date(Date.UTC(state.year, state.month, 0)).getUTCDate();
  return { first: `${state.year}-${mm}-01`, last: `${state.year}-${mm}-${String(days).padStart(2, '0')}` };
}

/* измерения фонда (§7) — повторяемые параметры; общие для шахматки, «Загрузки» и табло */
export function staysFundParams(p) {
  const f = staysState.filters;
  f.group_ids.forEach(v => p.append('group_ids', v));
  f.category_ids.forEach(v => p.append('category_ids', v));
  f.flag_ids.forEach(v => p.append('flag_ids', v));
  f.kind_ids.forEach(v => p.append('kind_ids', v));
  return p;
}
/* фильтры по гостям: «◆ Особый гость», VIP-код (или), поиск */
export function staysPeopleParams(p, f) {
  if (f.special) p.set('special', '1');
  f.vip_code_ids.forEach(v => p.append('vip_code_ids', v));
  if (f.q.trim()) p.set('q', f.q.trim());
}

/* Справочники модуля + фонд на сегодня (категории, узлы, объекты — версиями с даты, GET /fund/snapshot) */
let fundRefresh = null;
let cachedFund = null;

export function invalidateStaysFund() {
  fundRefresh = null;
  cachedFund = null;
}

export async function staysFund(force = false) {
  if (!force && fundRefresh && authContextIsCurrent(fundRefresh.auth)) return fundRefresh.promise;
  if (!force && cachedFund && authContextIsCurrent(cachedFund.auth)) return cachedFund.data;

  const refresh = {
    auth: authContextSnapshot(),
    promise: Promise.all([api('/api/stays/fund', { silent: true }),
      api('/api/stays/fund/snapshot?date=' + staysToday(), { silent: true })]).then(([dicts, snap]) => {
      const groups = Object.fromEntries(snap.groups.map(g => [g.id, g]));
      return { ...dicts, categories: snap.categories, groups: snap.groups, flags: snap.flags, flag_groups: snap.flag_groups, kinds: snap.kinds,
        /* объект снимка есть в фонде дня — «активен»; путь узла названиями — для подписи */
        units: snap.units.map(u => ({ ...u, active: true, group: u.path.map(id => groups[id]?.title || '').join(' / ') })) };
    }),
  };
  fundRefresh = refresh;
  try {
    const fund = await refresh.promise;
    if (fundRefresh === refresh && authContextIsCurrent(refresh.auth)) cachedFund = { auth: refresh.auth, data: fund };
    return fund;
  } finally {
    if (fundRefresh === refresh) fundRefresh = null;
  }
}
