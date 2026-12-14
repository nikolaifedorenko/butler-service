"""«План на сегодня» из Графика: общий use-case для отметок и личного кабинета.

Вынесен из app/api/punches.py, потому что нужен двум API-модулям (punches и
auth_routes /me), а модули api не должны импортировать друг друга (контракт
import-linter). Лёгкий расчёт: отрезки смен (generated/manual) минус
согласованные отсутствия — доменные функции Графика, БЕЗ тяжёлого конвейера.
"""
from __future__ import annotations

import datetime as dt

from app.core.time import TZ, local_iso, local_now, to_local

from ..domain.types.entities import Absence
from ..ports.calculations import PlanReader


def day_bounds_utc(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    lo = dt.datetime.combine(day, dt.time(0), TZ).astimezone(dt.UTC)
    return lo, lo + dt.timedelta(days=1)


def plan_for_date(reader: PlanReader, emp_id: int, today: dt.date,
                   at_ts: dt.datetime | None = None) -> tuple[dict | None, dt.datetime | None, dt.datetime | None, dt.date, tuple]:
    """План на «сегодня» из Графика (generated/manual); ранним утром учитывается
    вчерашняя смена через полночь. Возвращает (shift_brief | None, plan_start, plan_end,
    plan_date, subintervals)."""
    yesterday = today - dt.timedelta(days=1)
    lo, _ = day_bounds_utc(yesterday)
    _, hi = day_bounds_utc(today)
    rows = reader.shifts([emp_id], lo, hi)
    now = at_ts or local_now()
    today_rows: list[tuple[dict, dt.datetime, dt.datetime]] = []
    y_rows: list[tuple[dict, dt.datetime, dt.datetime]] = []
    for row in rows:
        start, end = to_local(row.start_utc), to_local(row.end_utc)
        # в ответ API идёт словарь (время — местное, строкой); моменты — рядом, для сравнений
        item = {"id": row.id, "source": row.source, "start": local_iso(start), "end": local_iso(end),
                "start_hm": start.strftime("%H:%M"), "end_hm": end.strftime("%H:%M"),
                "date": row.date.isoformat()}
        (y_rows if row.date == yesterday else today_rows).append((item, start, end))
    active_yesterday = [r for r in y_rows if r[2] >= now]
    if active_yesterday and not today_rows:
        item, start, end = active_yesterday[-1]
        return item, start, end, yesterday, subintervals(reader, emp_id, yesterday)
    if today_rows:
        item, start, end = today_rows[0]
        return item, start, end, today, subintervals(reader, emp_id, today)
    return None, None, None, today, ()


def subintervals(reader: PlanReader, emp_id: int, day: dt.date) -> tuple:
    """Ожидаемые подинтервалы дня: отрезки смен минус согласованные отсутствия
    (доменные функции Графика — лёгкий расчёт вкладки, не тяжёлый конвейер)."""
    from ..domain.schedule.expected_subintervals import expected_subintervals
    from ..domain.schedule.merge_absences import merge_absences
    from ..domain.schedule.shift_segments import merge_spans
    lo, hi = day_bounds_utc(day)
    rows = reader.shifts([emp_id], lo, hi)
    spans = [(max(r.start_utc, lo), min(r.end_utc, hi)) for r in rows]
    spans = [(a, b) for a, b in spans if a < b]
    absences = reader.absences([emp_id], lo, hi)
    merged_abs = merge_absences([Absence(str(a.employee_id), a.start_utc, a.end_utc) for a in absences])
    return expected_subintervals(merge_spans(spans), merged_abs, day)
