"""Чтение первичного документа. Период сетки и сброса определяется одним правилом."""
from __future__ import annotations

import datetime as dt

from app.core.principal import Principal
from app.core.time import now as now_utc

from ..domain.types.entities import Period
from ..ports.screens import ScreenReader
from . import timesheet_edit
from .months import half_month_period, month_period
from .period_params import ensure_period
from .texts import fmt_hours_strict, hm


def grid_period(year: int, month: int, half: int | None, granularity: str) -> Period:
    if granularity == "half_month" and half:
        return half_month_period(year, month, 2 if half == 2 else 1)
    return month_period(year, month)


def tabel(reader: ScreenReader, principal: Principal, year: int, month: int,
          half: int | None = None) -> dict:
    ensure_period(year, month)
    p = reader.engine(principal, now_utc())
    granularity = p.settings.load(month_period(year, month)).period_granularity
    period = grid_period(year, month, half, granularity)
    st = p.settings.load(period)
    emps = reader.employees(period.start, period.end)
    rows = reader.cells([e["id"] for e in emps], period)
    days = [period.start + dt.timedelta(days=i)
            for i in range((period.end - period.start).days + 1)]
    titles = reader.code_titles()

    documents = reader.code_documents()
    locks = timesheet_edit.lock_states([str(e["id"]) for e in emps], period.start, p)
    out = []
    for e in emps:
        cells, plan, missing = {}, 0, []
        for d in days:
            r = rows.get((e["id"], d))
            if r:
                policy = st.day_code_policy.get(r.code)
                value = (f"{r.code} {fmt_hours_strict(r.plan_minutes, e['id'], d)}"
                         if policy and policy.carries_hours else r.code)
                cells[d.isoformat()] = {"code": r.code, "hours": r.plan_minutes / 60,
                                        "source": r.source, "note": r.note, "value": value}
                plan += r.plan_minutes
            else:
                missing.append(d.isoformat())
        out.append({"employee": e, "cells": cells, "plan_hours": plan / 60,
                    "missing_days": missing, "lock": locks[str(e["id"])]})
    perms = reader.permissions(principal)
    return {"year": year, "month": month, "half": half, "granularity": granularity,
            "period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
            "days": [d.isoformat() for d in days],
            "colors": reader.code_colors(),
            "codes": [{"code": code, "title": titles.get(code, ""),
                       "carries_hours": p.carries_hours, "accepts_ut": p.accepts_ut,
                       "counts_in_ut": p.counts_in_ut, "plan_equals_fact_auto": p.plan_equals_fact_auto,
                       # шаблон заявления кода: слой 0 печатает по коду,
                       # словарь смен в заявлениях больше не участвует
                       "doc_type": documents.get(code, "")}
                      for code, p in st.day_code_policy.items()],
            "values": sorted(st.windows.keys()),
            # границы окон по значениям («Я 12» → 08:00–20:00): подсказки плашек
            # в редакторе ячейки — редактор собирает значения только из справочников
            "windows": {v: [hm(w.start_minute), hm(w.end_minute)]
                        for v, w in st.windows.items()},
            "can_edit": "tabel.edit" in perms, "rows": out}
