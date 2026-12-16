"""Периоды трудоустройства и видимость на включительном интервале."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


class Worker(Protocol):
    id: int
    hired_at: dt.date | None
    dismissed_at: dt.date | None
    active: bool


class Period(Protocol):
    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    note: str


@dataclass
class PeriodData:
    """Данные периода, в том числе для чтения старой карточки без записи в базу."""

    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    note: str


def legacy_period(emp: Worker) -> PeriodData:
    """Исторический интервал по датам карточки. Возвращает незаписанную строку."""
    return PeriodData(employee_id=emp.id, start_date=emp.hired_at or dt.date(2020, 1, 1),
                      end_date=emp.dismissed_at if not emp.active else None,
                      note="восстановлено по дате приёма/увольнения")


def employed_on(periods: Iterable[Period], date: dt.date) -> bool:
    return any(p.start_date <= date and (p.end_date is None or p.end_date >= date) for p in periods)


def ranges_from_periods(periods: Iterable[Period], first: dt.date,
                        last: dt.date) -> list[dict]:
    """То же, что employed_ranges, но по уже загруженным периодам (без запроса).

    Нужен в сборке сетки месяца: периоды всех сотрудников выбираются одним запросом,
    поэтому запрашивать их заново для каждой строки не нужно.
    """
    out = []
    for p in periods:
        s = max(p.start_date, first)
        e = min(p.end_date, last) if p.end_date else last
        if s <= e:
            out.append({"start": s.isoformat(), "end": e.isoformat(),
                        "open": p.end_date is None, "note": p.note or ""})
    return out


type Interval = tuple[dt.date, dt.date | None]


def calculation_interval(periods: Sequence[Interval], first: dt.date, last: dt.date) -> Interval:
    """Для непустой истории по возрастанию дат. Вне истории R35 выявит пустое пересечение."""
    for start, end in periods:
        if start <= last and (end is None or first <= end):
            return start, end
    return periods[-1]


def visible(active: bool, periods: Sequence[Interval], first: dt.date, last: dt.date) -> bool:
    """История приоритетнее статуса карточки. Для старых карточек решает active."""
    if not periods:
        return active
    return any(start <= last and (end is None or first <= end) for start, end in periods)


def board_visible(active: bool, dismissed_at: dt.date | None, periods: Sequence[Interval], day: dt.date) -> bool:
    """R38. Уволенных исключаем с доски даже при открытой сессии в последний день."""
    return (active or dismissed_at is None) and visible(active, periods, day, day)


def opening(current: dt.date, since: dt.date) -> Literal["keep", "extend", "split"]:
    if current == since:
        return "keep"
    return "extend" if current > since else "split"


def closing(start: dt.date, until: dt.date, old_note: str, note: str) -> tuple[dt.date, str] | None:
    """Увольнение до даты приёма отменяет период."""
    return None if until < start else (until, note or old_note)
