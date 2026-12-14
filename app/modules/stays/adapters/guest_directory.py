"""Одна страница справочника гостей и итог на том же снимке PostgreSQL."""
from __future__ import annotations

import datetime as dt
from calendar import isleap

from sqlalchemy import Integer, case, cast, extract, false, func, or_, select, true
from sqlalchemy.orm import Session, load_only
from sqlalchemy.sql import ColumnElement, Select, SQLColumnExpression
from sqlalchemy.sql.selectable import CTE, FromClause

from app.modules.guests.application.catalog import Guest, VipCode
from app.modules.guests.application.family import full_name
from app.modules.guests.application.guests import search_query

from ..ports.guest_reads import DirectoryEntry, PageParams
from .orm import Occupant, Reservation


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


def _matching_guest_ids(q: PageParams, today: dt.date, excluded: tuple[str, ...]) -> Select[int]:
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
            Reservation.status.not_in(excluded),
            Occupant.date_from <= (q.stayed_to or dt.date.max),
            Occupant.date_to > (q.stayed_from or dt.date.min),
        ))
    if q.birthday_days is not None:
        stmt = stmt.where(_birthday_in(today, q.birthday_days))
    return stmt


def _stay_stats(excluded: tuple[str, ...]) -> Select[int, dt.date, int]:
    return (select(Occupant.guest_id, func.max(Occupant.date_from).label("last_stay"),
                   func.count(Occupant.reservation_id.distinct()).label("stays"))
            .join(Reservation, Reservation.id == Occupant.reservation_id)
            .where(Reservation.status.not_in(excluded))
            .group_by(Occupant.guest_id))


def _order(q: PageParams, stats: CTE | None) -> tuple[ColumnElement, ...]:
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


class SqlGuestDirectory:
    def __init__(self, db: Session) -> None:
        self.db = db

    def page(self, q: PageParams, today: dt.date, excluded: tuple[str, ...]) -> tuple[int, list[DirectoryEntry]]:
        matched = _matching_guest_ids(q, today, excluded).cte("matching_guests")
        page_query = select(Guest.id).join(matched, matched.c.id == Guest.id)
        stats = None
        if q.sort in ("last_stay", "stays"):
            # Для сортировки по проживанию статистика нужна для всех подходящих гостей.
            stats = _stay_stats(excluded).join(matched, matched.c.id == Occupant.guest_id).cte("guest_stays")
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
            summary = _stay_stats(excluded).where(Occupant.guest_id == Guest.id).correlate(Guest).lateral("guest_stays")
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
        result = self.db.execute(stmt).all()
        return result[0].total, [
            DirectoryEntry(guest.id, full_name(guest), guest.special, guest.gender, guest.phone,
                           code, archived, last, stays)
            for _, guest, code, archived, last, stays in result if guest is not None
        ]
