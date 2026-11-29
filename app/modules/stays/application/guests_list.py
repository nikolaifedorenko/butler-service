"""Поиск и постраничная выборка справочника гостей (addendum §3)."""
from __future__ import annotations

import datetime as dt
from calendar import isleap
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Integer, case, cast, extract, false, func, or_, select, true
from sqlalchemy.orm import Session, load_only
from sqlalchemy.sql import ColumnElement, Select, SQLColumnExpression
from sqlalchemy.sql.selectable import CTE, FromClause

from app.core.time import local_date
from app.modules.guests.application.catalog import Guest, VipCode
from app.modules.guests.application.family import full_name
from app.modules.guests.application.guests import GuestError, format_phone, search_query

from ..adapters.orm import Occupant, Reservation

SORTS = ("name", "special", "last_stay", "stays")
MAX_LIMIT = 200
MAX_BIRTHDAY_DAYS = 366
NOT_STAYED = ("cancelled", "no_show")      # такие брони — не проживание: ни в счётчике, ни в периоде


@dataclass(frozen=True)
class GuestQuery:
    q: str = ""
    special: bool = False                  # только «◆ Особый гость»
    vip_code_id: int | None = None         # только с этим кодом
    stayed_from: dt.date | None = None
    stayed_to: dt.date | None = None
    birthday_days: int | None = None
    sort: str = "name"
    dir: Literal["asc", "desc"] = "asc"
    offset: int = 0
    limit: int = MAX_LIMIT

    def __post_init__(self) -> None:
        if self.stayed_from and self.stayed_to and self.stayed_to < self.stayed_from:
            raise GuestError("Конец периода раньше начала")
        if self.birthday_days is not None and not 0 <= self.birthday_days <= MAX_BIRTHDAY_DAYS:
            raise GuestError(f"День рождения — в ближайшие 0…{MAX_BIRTHDAY_DAYS} дней")
        if self.sort not in SORTS:
            raise GuestError("Неизвестная колонка сортировки")
        if self.dir not in ("asc", "desc"):
            raise GuestError("Направление сортировки — asc или desc")
        if self.offset < 0 or not 1 <= self.limit <= MAX_LIMIT:
            raise GuestError(f"limit — от 1 до {MAX_LIMIT}, offset — не меньше 0")


def days_to_birthday(birth: dt.date, today: dt.date) -> int:
    """Через сколько дней ближайший день рождения (сегодня — 0); 29 февраля в невисокосный
    год — 28 февраля."""
    for year in (today.year, today.year + 1):
        try:
            d = birth.replace(year=year)
        except ValueError:
            d = dt.date(year, 2, 28)
        if d >= today:
            return (d - today).days
    raise AssertionError("недостижимо")          # pragma: no cover


def _lower(value: SQLColumnExpression[str]) -> ColumnElement[str]:
    # Unicode для регистра, сравнение и порядок по кодовым точкам.
    return func.lower(value.collate("unicode")).collate("C")


def _has_stay(*criteria: ColumnElement[bool]) -> ColumnElement[bool]:
    return (select(Occupant.id)
            .join(Reservation, Reservation.id == Occupant.reservation_id)
            .where(Occupant.guest_id == Guest.id, *criteria)
            .exists())


def _birthday_in(today: dt.date, days: int) -> ColumnElement[bool]:
    month = cast(extract("month", Guest.birth_date), Integer)
    day = cast(extract("day", Guest.birth_date), Integer)

    def anniversary(year: int):
        actual_day = day if isleap(year) else case(((month == 2) & (day == 29), 28), else_=day)
        return func.make_date(year, month, actual_day)

    this_year = anniversary(today.year)
    next_birthday = case((this_year >= today, this_year), else_=anniversary(today.year + 1))
    return next_birthday - today <= days


def _matching_guest_ids(q: GuestQuery) -> Select[int]:
    stmt = select(Guest.id)
    if q.special:
        stmt = stmt.where(Guest.special.is_(True))
    if q.vip_code_id is not None:
        stmt = stmt.where(Guest.vip_code_id == q.vip_code_id)
    needle = search_query(q.q)
    if "\x00" in needle:
        return stmt.where(false())  # В PostgreSQL строка не может содержать нулевой байт.
    if needle:
        stmt = stmt.where(or_(
            func.strpos(Guest.search_text.collate("C"), needle) > 0,
            _has_stay(func.strpos(_lower(Reservation.number), needle) > 0),
        ))
    if q.stayed_from or q.stayed_to:
        stmt = stmt.where(_has_stay(
            Reservation.status.not_in(NOT_STAYED),
            Occupant.date_from <= (q.stayed_to or dt.date.max),
            Occupant.date_to > (q.stayed_from or dt.date.min),
        ))
    if q.birthday_days is not None:
        stmt = stmt.where(_birthday_in(local_date(), q.birthday_days))
    return stmt


def _stay_stats() -> Select[int, dt.date, int]:
    return (select(Occupant.guest_id, func.max(Occupant.date_from).label("last_stay"),
                   func.count(Occupant.reservation_id.distinct()).label("stays"))
            .join(Reservation, Reservation.id == Occupant.reservation_id)
            .where(Reservation.status.not_in(NOT_STAYED))
            .group_by(Occupant.guest_id))


def _order(q: GuestQuery, stats: CTE | None) -> tuple[ColumnElement, ...]:
    name = (_lower(Guest.last_name), _lower(Guest.first_name), _lower(Guest.middle_name))
    keys: tuple[ColumnElement, ...]
    ties: tuple[ColumnElement, ...]
    if q.sort == "name":
        keys, ties = name, ()
    elif q.sort == "special":
        keys = (Guest.special.is_(False), Guest.vip_code_id.is_(None), func.coalesce(VipCode.code.collate("C"), ""))
        ties = name
    else:
        assert stats is not None
        keys = (func.coalesce(stats.c.last_stay, dt.date.min),) if q.sort == "last_stay" else (
            func.coalesce(stats.c.stays, 0),)
        ties = name
    ordered = tuple(key.desc() if q.dir == "desc" else key.asc() for key in keys)
    return (*ordered, *ties, Guest.id.asc())


def list_guests(db: Session, q: GuestQuery) -> dict:
    matched = _matching_guest_ids(q).cte("matching_guests")
    page_query = select(Guest.id).join(matched, matched.c.id == Guest.id)
    stats = None
    if q.sort in ("last_stay", "stays"):
        # Для сортировки по проживанию статистика нужна для всех подходящих гостей.
        stats = _stay_stats().join(matched, matched.c.id == Occupant.guest_id).cte("guest_stays")
        page_query = page_query.outerjoin(stats, stats.c.guest_id == Guest.id)
    elif q.sort == "special":
        page_query = page_query.outerjoin(VipCode, VipCode.id == Guest.vip_code_id)
    order = _order(q, stats)
    # OFFSET в PostgreSQL — bigint. Любое большее значение тоже означает пустую страницу.
    offset = min(q.offset, 2**63 - 1)
    page = page_query.order_by(*order).offset(offset).limit(q.limit).cte("guest_page")
    summary: FromClause
    summary_on: ColumnElement[bool]
    if stats is None:
        # По обычной сортировке историю читаем по индексу для каждого гостя выбранной страницы.
        summary = _stay_stats().where(Occupant.guest_id == Guest.id).correlate(Guest).lateral("guest_stays")
        summary_on = true()
    else:
        summary = stats
        summary_on = stats.c.guest_id == Guest.id
    # LEFT JOIN сохраняет total даже на пустой странице и общий снимок с данными страницы.
    total = select(func.count().label("total")).select_from(matched).subquery()
    stmt = (select(total.c.total, Guest, VipCode.code, VipCode.archived, summary.c.last_stay, summary.c.stays)
            .select_from(total).outerjoin(page, true())
            .outerjoin(Guest, Guest.id == page.c.id)
            .outerjoin(VipCode, VipCode.id == Guest.vip_code_id)
            .outerjoin(summary, summary_on)
            .options(load_only(Guest.last_name, Guest.first_name, Guest.middle_name, Guest.special,
                               Guest.gender, Guest.phone))
            .order_by(*order))
    result = db.execute(stmt).all()
    return {"total": result[0].total, "rows": [
        {"id": guest.id, "name": full_name(guest), "special": bool(guest.special),
         "vip_code": code or "", "vip_code_archived": bool(archived), "gender": guest.gender,
         "phone": format_phone(guest.phone), "last_stay": last.isoformat() if last else None, "stays": stays or 0}
        for _, guest, code, archived, last, stays in result if guest is not None
    ]}
