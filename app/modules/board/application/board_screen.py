"""Шахматка батлеров, табло дня и загрузка по дням (§6.2, §6.3).

Шахматка батлеров — только с фамилиями (``stays.view``); табло — на всех уровнях, поля по
уровню видимости (§8). Роутер проверяет право эндпоинта.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.core.errors import Validation
from app.modules.stays.application.context import NO_GUESTS, load_context
from app.modules.stays.application.rules import OFF
from app.modules.stays.application.visibility import Level
from app.modules.stays.ports.duty import DutyPort

from ..ports.day import DayReader
from . import boards, views

MAX_DAYS = 62


def butlers_board(db: Session, first: dt.date, last: dt.date, duty: DutyPort) -> dict:
    if last < first or (last - first).days + 1 > MAX_DAYS:
        raise Validation(f"Период — не больше {MAX_DAYS} дней")
    ctx = load_context(db, first, last, duty)
    people = sorted(set(ctx.escorts) | {ln.employee_id for ln in ctx.lines}, key=lambda e: ctx.name(e))
    rows = []
    for e in people:
        cells = []
        for d in ctx.days():
            st = ctx.duty.get((e, d), OFF)
            by_res = {s.reservation_id: s for s in ctx.stays_on(d)}
            units: list[dict] = []
            guests: list[str] = []
            for (rid, g), emps in ctx.cover(d).by_guest.items():
                if e in emps:
                    label = ctx.unit_label(by_res[rid].unit_id, d)
                    if label not in [u["label"] for u in units]:
                        units.append({"label": label, "reservation_id": rid})
                    if g != NO_GUESTS:
                        guests.append(ctx.guest_name(g))
            cells.append({"day": d.isoformat(), "code": st.code,
                          "duty": "absent" if st.code in ctx.codes else "shift" if st.on_shift else "off",
                          "units": units, "guests": guests, "load": round(ctx.loads(d).get(e, 0.0), 2),
                          "warnings": sorted({w.kind for w in ctx.warnings(d) if w.employee_id == e})})
        rows.append({"employee_id": e, "name": ctx.name(e), "escort": e in ctx.escorts, "cells": cells})
    return {"days": [d.isoformat() for d in ctx.days()], "limit": ctx.limit, "rows": rows}


def day_board(reader: DayReader, day: dt.date, level: Level, f: boards.DayFilters) -> dict:
    out = boards.day_board(reader, day, level, f)
    for key in ("covered", "declined", "need_replacement", "not_required", "special", "uncovered"):
        out["totals"].setdefault(key, None)         # уровню «загрузка» эти итоги не показываются
    return out


def occupancy(db: Session, first: dt.date, last: dt.date, f: views.BoardFilters) -> dict:
    return views.occupancy_grid(db, first, last, f)
