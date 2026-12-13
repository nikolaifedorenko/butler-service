"""Чтение табло в транзакции запроса. Контекст размещения и его ORM-объекты остаются здесь."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.guests.application.family import kin_among
from app.modules.guests.application.guests import text_search
from app.modules.stays.application.catalog import Companion, Logistics, Ooo, Reservation
from app.modules.stays.application.context import NO_GUESTS, StaysContext, load_context
from app.modules.stays.application.coverage import _known, rank_in_ctx
from app.modules.stays.application.view_filters import fund_match
from app.modules.stays.ports.duty import DutyPort

from ..ports import day as port


class _Context:
    """Один контекст на обе ночи. Повторное чтение строки, покрытия и ранга не обращается к БД."""

    def __init__(self, ctx: StaysContext, filters: port.DayFilters, *, names: bool, full: bool) -> None:
        self._ctx = ctx
        self._filters = filters
        self._search = text_search(filters.q, full) if names else None
        self._full = full
        self._today = {s.reservation_id: s for s in ctx.stays_on(ctx.last)}
        self._covers: dict[dt.date, port.Cover] = {}

    def bookings(self) -> list[port.Booking]:
        codes = self._ctx.vip_codes
        return [port.Booking(r.id, r.number, r.status, r.check_in, r.check_out, r.early, r.late, r.vip_code_id,
                             codes[r.vip_code_id].code if r.vip_code_id in codes else "")
                for r in self._ctx.res.values()]

    def stays_on(self, night: dt.date) -> dict[int, port.Stay]:
        return {s.reservation_id: port.Stay(s.reservation_id, tuple(g for g in s.guests if g != NO_GUESTS),
                                             s.need.required, s.need.declined, s.need.reasons)
                for s in self._ctx.stays_on(night)}

    def guests_of(self, rid: int, night: dt.date) -> list[port.Guest]:
        ctx = self._ctx
        occ = sorted((o for o in ctx.occ[rid] if o.date_from <= night < o.date_to and o.guest_id in ctx.guests),
                     key=lambda o: (o.role != "main", o.id))
        return [port.Guest(o.guest_id, ctx.guest_name(o.guest_id), o.role, bool(ctx.guests[o.guest_id].special),
                           ctx.guests[o.guest_id].preferences.get("allergy", "") if self._full else "")
                for o in occ]

    def guest_name(self, gid: int) -> str:
        return self._ctx.guest_name(gid) if gid != NO_GUESTS else ""

    def name(self, employee_id: int) -> str:
        return self._ctx.name(employee_id)

    def unit_of(self, rid: int, night: dt.date) -> tuple[int | None, int]:
        unit_id, piece = self._ctx.unit_of(rid, night)
        return unit_id, piece.category_id if piece else self._ctx.res[rid].category_id

    def unit_label(self, unit_id: int | None, night: dt.date) -> str:
        return self._ctx.unit_label(unit_id, night)

    def matches_fund(self, night: dt.date, unit_id: int | None, category_id: int | None) -> bool:
        return fund_match(self._ctx.fund.on(night), unit_id, category_id, self._filters)

    def matches_search(self, rid: int, guests: list[port.Guest], label: str) -> bool:
        ts = self._search
        return (ts is None or ts.reservation(self._ctx.res[rid])
                or any(ts.guest(self._ctx.guests[g.id]) for g in guests) or ts.text(label))

    def cover(self, night: dt.date) -> port.Cover:
        if night not in self._covers:
            cover = self._ctx.cover(night)
            replacements = {w.reservation_id for w in self._ctx.warnings(night)
                            if w.kind == "need_replacement" and w.reservation_id is not None}
            self._covers[night] = port.Cover(cover.by_guest, set(cover.uncovered), replacements)
        return self._covers[night]

    def candidates(self, rid: int, known: port.Known) -> list[dict[str, str | float | int | bool]]:
        stay = self._today[rid]
        return rank_in_ctx(self._ctx, self._ctx.last, [stay], set(stay.guests), known)


class SqlDayReader:
    def __init__(self, db: Session, duty: DutyPort) -> None:
        self._db = db
        self._duty = duty

    def context(self, prev: dt.date, day: dt.date, filters: port.DayFilters, *, names: bool, full: bool) -> port.DayContext:
        return _Context(load_context(self._db, prev, day, self._duty), filters, names=names, full=full)

    def no_shows(self, day: dt.date) -> list[port.NoShow]:
        query = select(Reservation).where(Reservation.status == "no_show", Reservation.check_in == day)
        return [port.NoShow(r.id, r.number, r.status, r.category_id) for r in self._db.scalars(query)]

    def logistics(self, ids: list[int], day: dt.date) -> dict[int, list[port.Logistics]]:
        query = select(Logistics).where(Logistics.reservation_id.in_(ids)).order_by(Logistics.time)
        result: dict[int, list[port.Logistics]] = {}
        for item in self._db.scalars(query):
            if item.date in (None, day):
                result.setdefault(item.reservation_id, []).append(
                    {"kind": item.kind, "time": item.time, "description": item.description})
        return result

    def companions(self, ids: list[int]) -> dict[int, list[port.Companion]]:
        query = select(Companion).where(Companion.reservation_id.in_(ids))
        result: dict[int, list[port.Companion]] = {}
        for item in self._db.scalars(query):
            result.setdefault(item.reservation_id, []).append({"kind": item.kind, "description": item.description})
        return result

    def known(self, guest_ids: set[int], day: dt.date) -> port.Known:
        return _known(self._db, guest_ids, day)

    def relatives(self, present: set[int]) -> dict[int, list[tuple[int, str]]]:
        return kin_among(self._db, present)

    def out_of_order(self, day: dt.date) -> list[port.OutOfOrder]:
        query = select(Ooo).where((Ooo.start == day) | (Ooo.end == day)).order_by(Ooo.start, Ooo.id)
        return [port.OutOfOrder(h.id, h.unit_id, h.reason, h.start, h.end, h.start_half, h.end_half, h.version)
                for h in self._db.scalars(query)]
