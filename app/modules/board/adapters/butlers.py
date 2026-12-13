"""Один контекст на весь период, общие расчёты всех батлеров на каждую дату."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.stays.application.context import NO_GUESTS, load_context
from app.modules.stays.ports.duty import DutyPort

from ..ports.butlers import Assignment, Duty


@dataclass
class SqlButlerReader:
    _db: Session
    _duty: DutyPort

    def duty(self, first: dt.date, last: dt.date) -> Duty:
        ctx = load_context(self._db, first, last, self._duty)
        people = set(ctx.escorts) | {ln.employee_id for ln in ctx.lines}
        days = ctx.days()
        assignments = {}
        for d in days:
            by_res = {s.reservation_id: s for s in ctx.stays_on(d)}
            assignments[d] = [Assignment(rid, ctx.unit_label(by_res[rid].unit_id, d),
                                         ctx.guest_name(g) if g != NO_GUESTS else None, emps)
                              for (rid, g), emps in ctx.cover(d).by_guest.items()]
        return Duty(days, {e: ctx.name(e) for e in people}, set(ctx.escorts),
                    {key: (st.code, st.on_shift) for key, st in ctx.duty.items()}, ctx.codes, ctx.limit, assignments,
                    {d: ctx.loads(d) for d in days},
                    {d: [(w.employee_id, w.kind) for w in ctx.warnings(d)] for d in days})
