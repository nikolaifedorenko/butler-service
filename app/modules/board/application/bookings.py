"""Вкладка «Брони» (спецификация фонда по версиям §8): плоский список бронирований с фильтрами §7
и сортировкой на сервере. Фильтры фонда — те же, что у шахматки (BoardFilters), и проверяются по
фонду каждого дня брони. Данные грузятся пакетами: число запросов не зависит от числа броней."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import ColumnElement, Date, cast, literal, null, or_, select, union_all
from sqlalchemy.orm import Session

from app.core.time import local_iso, local_midnight
from app.modules.fund.application.fund_versions import FundTimeline, boundary_pos, fund_day, fund_for_stays
from app.modules.guests.application.catalog import Guest, VipCode
from app.modules.guests.application.guests import short_name, text_search
from app.modules.people.application.catalog import Employee
from app.modules.stays.application import allocation
from app.modules.stays.application.catalog import Assignment, CoverageLine, Label, Move, Occupant, Reservation
from app.modules.stays.application.context import load_context
from app.modules.stays.application.reservations import STATUS_TITLES
from app.modules.stays.application.rules import Piece, natural_key, pieces, segments
from app.modules.stays.application.view_filters import BoardFilters, ViewError, fund_match
from app.modules.stays.application.visibility import LEVEL_ORDER, Level

Mode = Literal["stay", "check_in", "check_out", "created"]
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


def _candidates(db: Session, q: BookingQuery):
    stmt = select(Reservation, Label).outerjoin(Label, Label.id == Reservation.label_id)
    first, last = q.first, q.last
    if q.mode == "stay":
        stmt = stmt.where(Reservation.check_in <= last, Reservation.check_out >= first)
    elif q.mode == "check_in":
        stmt = stmt.where(Reservation.check_in >= first, Reservation.check_in <= last)
    elif q.mode == "check_out":
        stmt = stmt.where(Reservation.check_out >= first, Reservation.check_out <= last)
    else:
        one = dt.timedelta(days=1)
        stmt = stmt.where(Reservation.created_at >= local_midnight(first),
                          Reservation.created_at < local_midnight(last + one))
    if q.statuses:
        stmt = stmt.where(Reservation.status.in_(q.statuses))
    if q.label_ids:
        stmt = stmt.where(Reservation.label_id.in_(q.label_ids))
    return db.execute(stmt).all()


def _label_on(fund: FundTimeline, unit_id: int, day: dt.date) -> str:
    u = fund.unit(unit_id, day)
    return u.label if u is not None else ""


def _piece_passes(fund: FundTimeline, p: Piece, unit_id: int | None, day: dt.date, f: BoardFilters) -> bool:
    return fund_match(fund.on(day), unit_id, p.category_id, f)


def _escorted(db: Session, items: list[_Item], win_a: dt.date, win_b: dt.date) -> list[_Item]:
    """«С сопровождением» (§5): батлер нужен по правилам брони (EscortNeed) хотя бы в одну её ночь
    в окне [win_a, win_b] (окно — период запроса, не больше MAX_DAYS) — один контекст покрытия на окно."""
    one = dt.timedelta(days=1)
    spans = {it.r.id: (max(it.r.check_in, win_a), min(it.r.check_out - one, win_b)) for it in items
             if it.r.status in allocation.OCCUPYING}
    spans = {rid: (a, b) for rid, (a, b) in spans.items() if a <= b}
    if not spans:
        return []
    ctx = load_context(db, min(a for a, _ in spans.values()), max(b for _, b in spans.values()), None)
    needed = set()
    for d in ctx.days():
        needed |= {s.reservation_id for s in ctx.stays_on(d) if s.need.required
                   and s.reservation_id in spans and spans[s.reservation_id][0] <= d <= spans[s.reservation_id][1]}
    return [it for it in items if it.r.id in needed]


def find_bookings(db: Session, q: BookingQuery, level: Level) -> list[dict]:
    """Все брони, подходящие под запрос, в порядке сортировки (без среза страницы)."""
    if LEVEL_ORDER[level] < LEVEL_ORDER["names"]:
        raise PermissionError("Список броней без фамилий не показывается")
    f = q.filters.for_level(level)
    cand = _candidates(db, q)
    if not cand:
        return []
    rids = [r.id for r, _ in cand]
    # переезды и назначения — один запрос (UNION ALL): бюджет SQL вкладки — 12 запросов (§8, §10)
    moves: dict[int, list] = {rid: [] for rid in rids}
    asg: dict[tuple[int, int], int | None] = {}
    both: Any = union_all(
        select(literal("m").label("kind"), Move.reservation_id.label("rid"), Move.category_id.label("a"),
               literal(0).label("b"), Move.move_date.label("d")).where(Move.reservation_id.in_(rids)),
        select(literal("a"), Assignment.reservation_id, Assignment.seg_index, Assignment.unit_id,
               cast(null(), Date)).where(Assignment.reservation_id.in_(rids)),
        select(literal("s"), Assignment.reservation_id, Assignment.start_pos, literal(0),
               cast(null(), Date)).where(Assignment.reservation_id.in_(rids), Assignment.start_pos.is_not(None)))
    starts: dict[int, list[int]] = {}
    for kind, rid, a, b, d in db.execute(both):
        if kind == "m":
            moves[rid].append((d, a))
        elif kind == "s":
            starts.setdefault(rid, []).append(a)
        else:
            asg[(rid, a)] = b
    occ: dict[int, list[Occupant]] = {rid: [] for rid in rids}
    guests: dict[int, Guest] = {}
    for o, g in db.execute(select(Occupant, Guest).join(Guest, Guest.id == Occupant.guest_id)
                           .where(Occupant.reservation_id.in_(rids)).order_by(Occupant.date_from, Occupant.id)):
        occ[o.reservation_id].append(o)
        guests[g.id] = g
    fund = fund_for_stays(db, min(r.check_in for r, _ in cand), max(r.check_out for r, _ in cand))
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
        it.main = short_name(guests[main.guest_id]) if main and main.guest_id in guests else ""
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
    ts = text_search(f.q, level == "full")       # ниже полного — только ФИО и номер брони (решение 8)
    if ts is not None:
        items = [it for it in items if ts.reservation(it.r) or ts.text(" ".join(lbl for _, lbl in it.units))
                 or any(ts.guest(guests[o.guest_id]) for o in it.occ if o.guest_id in guests)]
    if q.with_warnings:
        state = allocation.current_state(db)
        flagged = {rid for w in state.warnings for rid in state.members[w.key]}
        items = [it for it in items if it.r.id in flagged]

    _attach_butlers(db, items)
    if f.employee_id:
        items = [it for it in items if f.employee_id in it.butler_ids]
    if f.escorted_only:      # самый дорогой фильтр (контекст покрытия) — последним, по уже суженному списку
        esc_a = q.first
        esc_b = q.last if q.mode != "created" else q.first + dt.timedelta(days=MAX_DAYS - 1)
        items = _escorted(db, items, esc_a, esc_b)
    code_ids = {it.r.vip_code_id for it in items if it.r.vip_code_id is not None}
    codes = dict(db.execute(select(VipCode.id, VipCode.code).where(VipCode.id.in_(code_ids))).all()) if code_ids else {}
    return [_row(it, codes) for it in _sorted(items, q)]


def _attach_butlers(db: Session, items: list[_Item]) -> None:
    """Батлеры брони — по строкам покрытия на её ночи (на бронь или на её группу); один запрос."""
    if not items:
        return
    rids = [it.r.id for it in items]
    gids = {it.r.group_id for it in items if it.r.group_id is not None}
    cond: ColumnElement[bool] = CoverageLine.reservation_id.in_(rids)
    if gids:
        cond = or_(cond, CoverageLine.group_id.in_(gids))
    by_res: dict[int, list[CoverageLine]] = {}
    by_group: dict[int, list[CoverageLine]] = {}
    names: dict[int, str] = {}
    for ln, short, full in db.execute(select(CoverageLine, Employee.short_name, Employee.full_name)
                                      .join(Employee, Employee.id == CoverageLine.employee_id).where(cond)
                                      .order_by(CoverageLine.day, CoverageLine.id)):
        names[ln.employee_id] = short or full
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
                it.butlers.append(names[ln.employee_id])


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


def list_bookings(db: Session, q: BookingQuery, level: Level) -> dict:
    rows = find_bookings(db, q, level)
    return {"total": len(rows), "rows": rows[q.offset:q.offset + q.limit]}
