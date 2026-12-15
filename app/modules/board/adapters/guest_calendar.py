"""Пакетное чтение профилей и контекста проживания для календаря гостей."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import extract, or_, select
from sqlalchemy.orm import Session, load_only

from app.modules.guests.application.guests import short_name
from app.modules.guests.models import Guest, GuestLink, VipCode
from app.modules.stays.application import mine
from app.modules.stays.application.context import load_context
from app.modules.stays.ports.guest_calendar import EventCode, EventGuest, EventOccupant, EventWindow
from app.modules.stays.queries import guest_ids_query


class SqlCalendarReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def visible(self, scope: int | None) -> dict[int, EventGuest]:
        selected = select(Guest).options(load_only(
            Guest.id, Guest.last_name, Guest.first_name, Guest.birth_date, Guest.special_dates,
            Guest.special, Guest.vip_code_id,
        ))
        if scope is not None:
            selected = selected.where(Guest.id.in_(guest_ids_query(scope)))
        return {g.id: EventGuest(short_name(g), g.birth_date, g.special_dates, g.special, g.vip_code_id)
                for g in self.db.scalars(selected)}

    def owned(self, employee_id: int) -> set[int]:
        return mine.my_guest_ids(self.db, employee_id)

    def weddings(self, scope: int | None, first: dt.date) -> list[tuple[int, int, dt.date | None]]:
        date = GuestLink.marriage_start
        query = select(GuestLink.guest_a_id, GuestLink.guest_b_id, date).where(
            GuestLink.kind == "spouse", GuestLink.former.is_(False),
            date < first.replace(month=1), extract("month", date) == first.month,
        ).order_by(GuestLink.id)
        if scope is not None:
            owned = select(guest_ids_query(scope).cte("event_guest_ids").c.guest_id)
            query = query.where(or_(GuestLink.guest_a_id.in_(owned), GuestLink.guest_b_id.in_(owned)))
        return [(a, b, start) for a, b, start in self.db.execute(query)]

    def codes(self, ids: set[int] | None) -> list[EventCode]:
        query = select(VipCode).order_by(VipCode.sort_order, VipCode.code)
        if ids is not None:
            query = query.where(VipCode.id.in_(ids))
        return [EventCode(code.id, code.code, code.archived) for code in self.db.scalars(query)]

    def window(self, first: dt.date, last: dt.date, ids: set[int]) -> EventWindow:
        ctx = load_context(self.db, first, last, None, fund_window_only=True, scope_guest_ids=ids)

        def butlers(rid: int, gid: int, day: dt.date) -> tuple[int, ...]:
            return ctx.cover(day).by_guest.get((rid, gid), ())

        def label(rid: int, day: dt.date) -> str:
            return ctx.unit_label(ctx.unit_of(rid, day)[0], day)

        return EventWindow(
            {rid: [EventOccupant(o.guest_id, o.date_from, o.date_to) for o in occ] for rid, occ in ctx.occ.items()},
            {rid: r.status for rid, r in ctx.res.items()}, butlers, label,
        )
