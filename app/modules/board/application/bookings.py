"""Вкладка «Брони» (спецификация фонда по версиям §8): плоский список бронирований с фильтрами §7
и сортировкой на сервере. Фильтры фонда — те же, что у шахматки (BoardFilters), и проверяются по
фонду каждого дня брони. Данные грузятся пакетами: число запросов не зависит от числа броней."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Literal

from app.core.time import local_iso
from app.modules.fund.application.fund_versions import FundTimeline, boundary_pos, fund_day
from app.modules.guests.application.guests import TextSearch, text_search
from app.modules.stays.application import allocation
from app.modules.stays.application.reservations import STATUS_TITLES
from app.modules.stays.application.rules import Piece, natural_key, pieces, segments
from app.modules.stays.application.view_filters import BoardFilters, ViewError, fund_match
from app.modules.stays.application.visibility import LEVEL_ORDER, Level

from ..ports.bookings import BookingReader, CoverageLine, Mode
from ..ports.placement import Label, Occupant, Reservation

type Bookings = BookingReader[FundTimeline, allocation.AllocationState, TextSearch]

MODES = ("stay", "check_in", "check_out", "created")
SORTS = ("number", "guest", "check_in", "check_out", "nights", "category", "unit", "status", "created_at")
MAX_LIMIT = 200
MAX_DAYS = 366


@dataclass(frozen=True)
class BookingQuery:
    first: dt.date
    last: dt.date
    mode: Mode = "stay"
    filters: BoardFilters = field(default_factory=BoardFilters)
    statuses: tuple[str, ...] = ()
    label_ids: tuple[int, ...] = ()
    unassigned: bool = False
    with_warnings: bool = False
    sort: str = "check_in"
    dir: Literal["asc", "desc"] = "asc"
    offset: int = 0
    limit: int = MAX_LIMIT

    def __post_init__(self) -> None:
        if self.last < self.first:
            raise ViewError("Конец периода раньше начала")
        if (self.last - self.first).days + 1 > MAX_DAYS:
            raise ViewError(f"Период списка броней — не больше {MAX_DAYS} дней")
        if self.mode not in MODES:
            raise ViewError("Неизвестный режим попадания в период")
        if self.sort not in SORTS:
            raise ViewError("Неизвестная колонка сортировки")
        if self.dir not in ("asc", "desc"):
            raise ViewError("Направление сортировки — asc или desc")
        if bad := [s for s in self.statuses if s not in STATUS_TITLES]:
            raise ViewError(f"Неизвестный статус: {', '.join(bad)}")
        if self.offset < 0 or not 1 <= self.limit <= MAX_LIMIT:
            raise ViewError(f"limit — от 1 до {MAX_LIMIT}, offset — не меньше 0")


@dataclass
class _Item:
    """Бронь с производными полями — для фильтров и сортировки."""
    r: Reservation
    label: Label | None
    occ: list[Occupant]
    pieces: list[Piece]
    units: list[tuple[int | None, str]]          # (объект, обозначение на дату части), подряд без повторов
    categories: list[str]
    butlers: list[str] = field(default_factory=list)
    butler_ids: set[int] = field(default_factory=set)
    main: str = ""
    special: bool = False        # «◆ Особый гость» среди проживающих брони
    upgrade: str = ""            # «апгрейд: оплачена DKG», если оплата за другую категорию


def _label_on(fund: FundTimeline, unit_id: int, day: dt.date) -> str:
    u = fund.unit(unit_id, day)
    return u.label if u is not None else ""


def _piece_passes(fund: FundTimeline, p: Piece, unit_id: int | None, day: dt.date, f: BoardFilters) -> bool:
    return fund_match(fund.on(day), unit_id, p.category_id, f)


def _escorted(reader: Bookings, items: list[_Item], win_a: dt.date, win_b: dt.date) -> list[_Item]:
    """«С сопровождением» (§5): батлер нужен по правилам брони (EscortNeed) хотя бы в одну её ночь
    в окне [win_a, win_b] (окно — период запроса, не больше MAX_DAYS) — один контекст покрытия на окно."""
    one = dt.timedelta(days=1)
    spans = {it.r.id: (max(it.r.check_in, win_a), min(it.r.check_out - one, win_b)) for it in items
             if it.r.status in allocation.OCCUPYING}
    spans = {rid: (a, b) for rid, (a, b) in spans.items() if a <= b}
    if not spans:
        return []
    required = reader.required(min(a for a, _ in spans.values()), max(b for _, b in spans.values()))
    needed = {rid for day, ids in required.items() for rid in ids
              if rid in spans and spans[rid][0] <= day <= spans[rid][1]}
    return [it for it in items if it.r.id in needed]


def find_bookings(reader: Bookings, q: BookingQuery, level: Level) -> list[dict]:
    """Все брони, подходящие под запрос, в порядке сортировки (без среза страницы)."""
    if LEVEL_ORDER[level] < LEVEL_ORDER["names"]:
        raise PermissionError("Список броней без фамилий не показывается")
    f = q.filters.for_level(level)
    ts = text_search(f.q, level == "full")
    cand = reader.candidates(q.first, q.last, q.mode, q.statuses, q.label_ids, ts)
    if not cand:
        return []
    rids = [r.id for r, _ in cand]
    placement, guests = reader.placement(rids, ts)
    moves, asg = placement.moves, placement.assignments
    starts, occ = placement.starts, placement.occupants
    fund = reader.fund_for_stays(min(r.check_in for r, _ in cand), max(r.check_out for r, _ in cand))
    # окно фонда — с дня до самого раннего заезда по самый поздний выезд: его границы — все границы
    # версий внутри проживаний, части те же, что у распределения (version_cuts — лишний запрос бюджета)
    cuts = [boundary_pos(d) for d in fund.boundaries()]
    items: list[_Item] = []
    for r, lb in cand:
        ps = pieces(segments(r.check_in, r.check_out, r.early, r.late, r.category_id, moves[r.id]),
                    allocation.own_cuts(cuts, starts, r.id))
        live = r.status in allocation.OCCUPYING
        units: list[tuple[int | None, str]] = []
        cats: list[str] = []
        for p in ps:
            uid = asg.get((r.id, p.index)) if live else None
            day = fund_day(p.start_pos)
            if uid is not None and (not units or units[-1][0] != uid):
                units.append((uid, _label_on(fund, uid, day)))
            cat = fund.category(p.category_id, day) if fund.parts else None
            code = cat.code if cat is not None else "?"
            if not cats or cats[-1] != code:
                cats.append(code)
        it = _Item(r, lb, occ[r.id], ps, units, cats)
        if r.paid_category_id and r.paid_category_id != r.category_id:
            paid = fund.category(r.paid_category_id, r.check_in) if fund.parts else None
            it.upgrade = f"апгрейд: оплачена {paid.code if paid else '?'}"
        it.special = any(guests[o.guest_id].special for o in it.occ if o.guest_id in guests)
        mains = [o for o in it.occ if o.role == "main"]
        on_day = max(r.check_in, q.first) if q.mode == "stay" else r.check_in
        main = next((o for o in mains if o.date_from <= on_day < o.date_to), mains[0] if mains else None)
        it.main = guests[main.guest_id].short if main and main.guest_id in guests else ""
        items.append(it)

    # фильтры фонда: бронь проходит, если хотя бы одна её часть в окне проходит по фонду дня части
    has_fund_filter = bool(f.group_ids or f.category_ids or f.flag_ids or f.kind_ids or f.floor)
    # окно ночей: в режиме «проживание» — период запроса, в остальных — вся бронь
    win_a, win_b = (q.first, q.last) if q.mode == "stay" else (dt.date.min, dt.date.max)
    if has_fund_filter or q.unassigned:
        kept = []
        for it in items:
            in_win = [p for p in it.pieces if p.end >= win_a and p.start <= win_b] or it.pieces[:1]
            if q.unassigned and not (it.r.status in allocation.OCCUPYING
                                     and any(asg.get((it.r.id, p.index)) is None for p in in_win)):
                continue
            if has_fund_filter:
                if not fund.parts:
                    continue
                live = it.r.status in allocation.OCCUPYING
                if not any(_piece_passes(fund, p, asg.get((it.r.id, p.index)) if live else None,
                                         fund_day(p.start_pos), f) for p in in_win):
                    continue
            kept.append(it)
        items = kept

    if f.special:
        items = [it for it in items if it.special]
    if f.vip_code_ids:
        items = [it for it in items if it.r.vip_code_id in f.vip_code_ids]
    if ts is not None:
        items = [it for it in items if it.r.matched or ts.text(" ".join(lbl for _, lbl in it.units))
                 or any(guests[o.guest_id].matched for o in it.occ if o.guest_id in guests)]
    if q.with_warnings:
        state = reader.state()
        flagged = {rid for w in state.warnings for rid in state.members[w.key]}
        items = [it for it in items if it.r.id in flagged]

    _attach_butlers(reader, items)
    if f.employee_id:
        items = [it for it in items if f.employee_id in it.butler_ids]
    if f.escorted_only:      # самый дорогой фильтр (контекст покрытия) — последним, по уже суженному списку
        esc_a = q.first
        esc_b = q.last if q.mode != "created" else q.first + dt.timedelta(days=MAX_DAYS - 1)
        items = _escorted(reader, items, esc_a, esc_b)
    code_ids = {it.r.vip_code_id for it in items if it.r.vip_code_id is not None}
    codes = reader.codes(code_ids) if code_ids else {}
    return [_row(it, codes) for it in _sorted(items, q)]


def _attach_butlers(reader: Bookings, items: list[_Item]) -> None:
    """Батлеры брони — по строкам покрытия на её ночи (на бронь или на её группу); один запрос."""
    if not items:
        return
    rids = [it.r.id for it in items]
    gids = {it.r.group_id for it in items if it.r.group_id is not None}
    by_res: dict[int, list[CoverageLine]] = {}
    by_group: dict[int, list[CoverageLine]] = {}
    for ln in reader.lines(rids, gids):
        if ln.reservation_id is not None:
            by_res.setdefault(ln.reservation_id, []).append(ln)
        else:      # ck_stays_coverage_target: ровно один из двух id не NULL
            assert ln.group_id is not None
            by_group.setdefault(ln.group_id, []).append(ln)
    for it in items:
        r = it.r
        for ln in by_res.get(r.id, []) + (by_group.get(r.group_id, []) if r.group_id is not None else []):
            if r.check_in <= ln.day < r.check_out and ln.employee_id not in it.butler_ids:
                it.butler_ids.add(ln.employee_id)
                it.butlers.append(ln.name)


def _sort_key(sort: str):
    return {
        "number": lambda it: natural_key(it.r.number),
        "guest": lambda it: it.main.lower(),
        "check_in": lambda it: it.r.check_in,
        "check_out": lambda it: it.r.check_out,
        "nights": lambda it: (it.r.check_out - it.r.check_in).days,
        "category": lambda it: it.categories[0].lower() if it.categories else "",
        "unit": lambda it: natural_key(it.units[0][1]) if it.units else ((2,),),
        "status": lambda it: it.r.status,
        "created_at": lambda it: it.r.created_at,
    }[sort]


def _sorted(items: list[_Item], q: BookingQuery) -> list[_Item]:
    """Вторичные ключи — номер, затем id — всегда по возрастанию (устойчивая сортировка)."""
    items = sorted(items, key=lambda it: (natural_key(it.r.number), it.r.id))
    return sorted(items, key=_sort_key(q.sort), reverse=q.dir == "desc")


def _row(it: _Item, codes: dict[int, str]) -> dict:
    r = it.r
    return {"id": r.id, "number": r.number, "main_guest": it.main, "special": it.special,
            "vip_code": codes.get(r.vip_code_id or 0, ""), "escort_mode": r.escort_mode,
            "check_in": r.check_in.isoformat(), "check_out": r.check_out.isoformat(),
            "nights": (r.check_out - r.check_in).days,
            "category": " → ".join(it.categories), "unit": " → ".join(lbl for _, lbl in it.units),
            "status": r.status, "status_title": STATUS_TITLES[r.status],
            "label": {"title": it.label.title, "color": it.label.color} if it.label else None,
            "upgrade": it.upgrade, "butlers": it.butlers, "early": r.early, "late": r.late,
            "created_at": local_iso(r.created_at, "minutes")}


def list_bookings(reader: Bookings, q: BookingQuery, level: Level) -> dict:
    rows = find_bookings(reader, q, level)
    return {"total": len(rows), "rows": rows[q.offset:q.offset + q.limit]}
