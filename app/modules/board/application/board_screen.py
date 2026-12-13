"""Шахматка батлеров, табло дня и загрузка по дням (§6.2, §6.3).

Шахматка батлеров — только с фамилиями (``stays.view``); табло — на всех уровнях, поля по
уровню видимости (§8). Роутер проверяет право эндпоинта.
"""
from __future__ import annotations

import datetime as dt

from app.core.errors import Validation
from app.modules.stays.application.visibility import Level

from ..ports.butlers import ButlerReader
from ..ports.day import DayReader
from . import boards, views

MAX_DAYS = 62


def butlers_board(reader: ButlerReader, first: dt.date, last: dt.date) -> dict:
    if last < first or (last - first).days + 1 > MAX_DAYS:
        raise Validation(f"Период — не больше {MAX_DAYS} дней")
    ctx = reader.duty(first, last)
    people = sorted(ctx.names, key=ctx.names.__getitem__)
    rows = []
    for e in people:
        cells = []
        for d in ctx.days:
            code, on_shift = ctx.shifts.get((e, d), (None, False))
            units: list[dict] = []
            guests: list[str] = []
            for a in ctx.assignments[d]:
                if e in a.employees:
                    if a.label not in [u["label"] for u in units]:
                        units.append({"label": a.label, "reservation_id": a.rid})
                    if a.guest is not None:
                        guests.append(a.guest)
            cells.append({"day": d.isoformat(), "code": code,
                          "duty": "absent" if code in ctx.codes else "shift" if on_shift else "off",
                          "units": units, "guests": guests, "load": round(ctx.loads[d].get(e, 0.0), 2),
                          "warnings": sorted({kind for employee, kind in ctx.warnings[d] if employee == e})})
        rows.append({"employee_id": e, "name": ctx.names[e], "escort": e in ctx.escorts, "cells": cells})
    return {"days": [d.isoformat() for d in ctx.days], "limit": ctx.limit, "rows": rows}


def day_board(reader: DayReader, day: dt.date, level: Level, f: boards.DayFilters) -> dict:
    out = boards.day_board(reader, day, level, f)
    for key in ("covered", "declined", "need_replacement", "not_required", "special", "uncovered"):
        out["totals"].setdefault(key, None)         # уровню «загрузка» эти итоги не показываются
    return out


def occupancy(reader: views.Views, first: dt.date, last: dt.date, f: views.BoardFilters) -> dict:
    return views.occupancy_grid(reader, first, last, f)
