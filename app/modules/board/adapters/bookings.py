"""Чтение списка броней. Переезды и назначения объединены для сохранения бюджета SQL."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import ColumnElement, Date, cast, literal, null, or_, select, union_all

from app.core.time import local_midnight
from app.modules.guests.application.catalog import Guest
from app.modules.guests.application.guests import TextSearch
from app.modules.people.application.catalog import Employee
from app.modules.stays.application.catalog import Assignment, CoverageLine, Label, Move, Occupant, Reservation
from app.modules.stays.application.context import load_context

from ..ports import bookings as port
from ..ports import placement as data
from .placement import SqlPlacement, guest, occupant, reservation


class SqlBookingReader(SqlPlacement):
    def candidates(self, first: dt.date, last: dt.date, mode: port.Mode, statuses: tuple[str, ...],
                   label_ids: tuple[int, ...], search: TextSearch | None) -> list[tuple[data.Reservation, data.Label | None]]:
        stmt = select(Reservation, Label).outerjoin(Label, Label.id == Reservation.label_id)
        if mode == "stay":
            stmt = stmt.where(Reservation.check_in <= last, Reservation.check_out >= first)
        elif mode == "check_in":
            stmt = stmt.where(Reservation.check_in >= first, Reservation.check_in <= last)
        elif mode == "check_out":
            stmt = stmt.where(Reservation.check_out >= first, Reservation.check_out <= last)
        else:
            one = dt.timedelta(days=1)
            stmt = stmt.where(Reservation.created_at >= local_midnight(first),
                              Reservation.created_at < local_midnight(last + one))
        if statuses:
            stmt = stmt.where(Reservation.status.in_(statuses))
        if label_ids:
            stmt = stmt.where(Reservation.label_id.in_(label_ids))
        return [(reservation(r, search), data.Label(lb.title, lb.color) if lb else None)
                for r, lb in self._db.execute(stmt)]

    def placement(self, ids: list[int], search: TextSearch | None) -> tuple[data.Placement, dict[int, data.Guest]]:
        # переезды и назначения — один запрос (UNION ALL): бюджет SQL вкладки — 12 запросов (§8, §10)
        moves: dict[int, list] = {rid: [] for rid in ids}
        asg: dict[tuple[int, int], int | None] = {}
        both: Any = union_all(
            select(literal("m").label("kind"), Move.reservation_id.label("rid"), Move.category_id.label("a"),
                   literal(0).label("b"), Move.move_date.label("d")).where(Move.reservation_id.in_(ids)),
            select(literal("a"), Assignment.reservation_id, Assignment.seg_index, Assignment.unit_id,
                   cast(null(), Date)).where(Assignment.reservation_id.in_(ids)),
            select(literal("s"), Assignment.reservation_id, Assignment.start_pos, literal(0),
                   cast(null(), Date)).where(Assignment.reservation_id.in_(ids), Assignment.start_pos.is_not(None)))
        starts: dict[int, list[int]] = {}
        for kind, rid, a, b, d in self._db.execute(both):
            if kind == "m":
                moves[rid].append((d, a))
            elif kind == "s":
                starts.setdefault(rid, []).append(a)
            else:
                asg[(rid, a)] = b
        occ: dict[int, list[data.Occupant]] = {rid: [] for rid in ids}
        guests: dict[int, data.Guest] = {}
        for o, g in self._db.execute(select(Occupant, Guest).join(Guest, Guest.id == Occupant.guest_id)
                               .where(Occupant.reservation_id.in_(ids)).order_by(Occupant.date_from, Occupant.id)):
            occ[o.reservation_id].append(occupant(o))
            guests[g.id] = guest(g, search)
        return data.Placement(moves, asg, starts, occ), guests

    def lines(self, ids: list[int], groups: set[int]) -> list[port.CoverageLine]:
        result = []
        cond: ColumnElement[bool] = CoverageLine.reservation_id.in_(ids)
        if groups:
            cond = or_(cond, CoverageLine.group_id.in_(groups))
        for ln, short, full in self._db.execute(select(CoverageLine, Employee.short_name, Employee.full_name)
                                          .join(Employee, Employee.id == CoverageLine.employee_id).where(cond)
                                          .order_by(CoverageLine.day, CoverageLine.id)):
            result.append(port.CoverageLine(ln.reservation_id, ln.group_id, ln.day, ln.employee_id, short or full))
        return result

    def required(self, first: dt.date, last: dt.date) -> dict[dt.date, set[int]]:
        ctx = load_context(self._db, first, last, None)
        return {d: {s.reservation_id for s in ctx.stays_on(d) if s.need.required} for d in ctx.days()}
