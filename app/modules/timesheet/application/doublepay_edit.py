"""Дни двойной оплаты (производственный календарь) и периоды работы с ВИП-гостями.

Календарь ведётся вручную: даты из производственного календаря / писем C&B вносятся
сразу на год вперёд и правятся по ходу года. В отмеченные дни переработки выводятся
к оплате кодами ДЯ2/ДН2 (двойной тариф). Отдельные списки — для сменных графиков
(2/2, 3/3…) и для пятидневки (или «для всех»).

ВИП-периоды назначаются конкретному сотруднику («с 01.09 по 14.09 работает с
ВИП-гостем») и действуют вместе с календарём без перемножения: день двойной,
если он есть в календаре ИЛИ покрыт ВИП-периодом.

Хранимых строк переработок нет: движок v7.1 собирает УТ при чтении (view), поэтому
правка календаря или ВИП-периода видна в расчёте сразу — отдельный пересчёт не
нужен и не выполняется (P0-4 ревью 20.10.2026: заглушка `recalc_double_rows`
и поле `recalculated` в ответах удалены — они обещали то, чего не происходит).
Закрытые периоды при этом не меняются: их результат пересчитывает только явный
`POST /api/mgmt/recalculate` (7.2, v7/R28).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from pydantic import BaseModel

from app.core.errors import NotFound, Validation
from app.core.operation import OperationStore
from app.core.principal import Principal
from app.core.time import WD_SHORT, now

from ..ports.calendar_store import CalendarStore
from ..ports.records import (
    DoublePayDay,
    Employee,
    VipDoublePay,
)
from .doublepay import REASON_TITLES, SCOPE_ALL, SCOPE_TITLES, SCOPES


@dataclass(frozen=True)
class CalendarPorts:
    calendar: CalendarStore
    operation: OperationStore


def _author_name(principal: Principal) -> str:
    if principal.employee:
        return principal.employee.display_name
    return principal.user.username


def _parse_date(raw: str) -> dt.date | None:
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _parse_dates_list(raw: str) -> list[dt.date]:
    """«2026-01-01, 07.01.2026 08.01.2026» → список дат (разделители: запятая, пробел, ;)."""
    out: list[dt.date] = []
    bad: list[str] = []
    for tok in re.split(r"[\s,;]+", (raw or "").strip()):
        if not tok:
            continue
        d = _parse_date(tok)
        if d is None:
            bad.append(tok)
        elif d not in out:
            out.append(d)
    if bad:
        raise Validation("Не понял даты: " + ", ".join(bad)
                                   + " (формат: 2026-01-01 или 01.01.2026)")
    return sorted(out)


def _day_dict(d: DoublePayDay) -> dict:
    return {"id": d.id, "date": d.date.isoformat(), "day": d.date.day, "month": d.date.month,
            "year": d.date.year, "weekday": WD_SHORT[d.date.weekday()],
            "is_weekend": d.date.weekday() >= 5,
            "scope": d.scope, "scope_title": SCOPE_TITLES.get(d.scope, d.scope),
            "note": d.note or ""}


def _vip_dict(v: VipDoublePay, emp: Employee | None) -> dict:
    days = (v.end_date - v.start_date).days + 1
    return {"id": v.id, "employee_id": v.employee_id,
            "employee_name": (emp.display_name if emp else f"#{v.employee_id}"),
            "employee_full_name": (emp.full_name if emp else ""),
            "start_date": v.start_date.isoformat(), "end_date": v.end_date.isoformat(),
            "days": days, "note": v.note or "", "author": v.created_by_name or ""}


def calendar(deps: CalendarPorts, year: int | None = None) -> dict:
    """Календарь двойных дней (за год или весь) + ВИП-периоды."""
    store = deps.calendar
    days = [_day_dict(d) for d in store.days(year)]
    vips = [_vip_dict(v, store.employee(v.employee_id)) for v in store.vips(year)]
    return {"days": days, "vip": vips, "year": year,
            "scopes": [{"id": s, "title": SCOPE_TITLES[s]} for s in SCOPES],
            "reason_titles": REASON_TITLES}


class DaysIn(BaseModel):
    dates: str = ""                        # список дат: «2026-01-01, 07.01.2026 …»
    start: str | None = None            # …или период start–end…
    end: str | None = None
    weekdays: list[int] | None = None   # …с фильтром по дням недели (0=пн … 6=вс)
    scope: str = SCOPE_ALL                 # shift | week5 | all
    note: str = ""


def add_days(deps: CalendarPorts, principal: Principal, payload: DaysIn) -> dict:
    """Добавить дни двойной оплаты: списком дат или периодом (можно с фильтром
    по дням недели — например все субботы года для пятидневки).
    Существующие даты обновляются (scope/примечание)."""
    with deps.operation.transaction():
        store = deps.calendar
        if payload.scope not in SCOPES:
            raise Validation("scope должен быть одним из: " + ", ".join(SCOPES))
        dates = _parse_dates_list(payload.dates)
        if payload.start or payload.end:
            start = _parse_date(payload.start or "")
            end = _parse_date(payload.end or "")
            if not start or not end:
                raise Validation("Период задаётся двумя датами (формат: 2026-01-01)")
            if end < start:
                raise Validation("Конец периода раньше начала")
            if (end - start).days > 1200:
                raise Validation("Слишком большой период (максимум ~3 года)")
            wd = set(payload.weekdays or [])
            d = start
            while d <= end:
                if not wd or d.weekday() in wd:
                    if d not in dates:
                        dates.append(d)
                d += dt.timedelta(days=1)
            dates.sort()
        if not dates:
            raise Validation("Не указано ни одной даты: список дат или период")
        note = (payload.note or "").strip()[:255]

        added, updated = 0, 0
        existing = {d.date: d for d in store.selected(dates)}

        for d in dates:
            row = existing.get(d)
            if row is None:
                store.add_day(d, payload.scope, note, principal.user.id, now())

                added += 1
            else:
                row.scope = payload.scope
                row.note = note
                updated += 1
        deps.operation.audit(principal, "doublepay_days_add", f"{dates[0]}..{dates[-1]}",
              {"count": len(dates), "added": added, "updated": updated,
               "scope": payload.scope, "note": note,
               "dates": [d.isoformat() for d in dates[:80]]})
        store.flush()
        return {"ok": True, "added": added, "updated": updated,
                "days": [_day_dict(d) for d in store.selected(dates)]}


def delete_day(deps: CalendarPorts, principal: Principal, day_id: int) -> dict:
    """Убрать день из календаря. Возвращает удалённую запись."""
    with deps.operation.transaction():
        store = deps.calendar
        row = store.day(day_id)
        if row is None:
            raise NotFound("День не найден")
        data = _day_dict(row)
        date = row.date
        store.delete_day(row)
        deps.operation.audit(principal, "doublepay_day_delete", date.isoformat(), data)
        return data


class VipIn(BaseModel):
    employee_id: int
    start_date: str
    end_date: str
    note: str = ""


def add_vip(deps: CalendarPorts, principal: Principal, payload: VipIn) -> dict:
    """Назначить сотруднику период двойных переработок (работа с ВИП-гостем)."""
    with deps.operation.transaction():
        store = deps.calendar
        emp = store.employee(payload.employee_id)
        if emp is None or emp.deleted_at is not None:
            raise NotFound("Сотрудник не найден")
        start = _parse_date(payload.start_date)
        end = _parse_date(payload.end_date)
        if not start or not end:
            raise Validation("Даты задаются в формате 2026-01-01 или 01.01.2026")
        if end < start:
            raise Validation("Конец периода раньше начала")
        if (end - start).days > 366:
            raise Validation("Слишком длинный период (максимум год)")
        vip = store.add_vip(
            emp.id, start, end, (payload.note or "").strip()[:255], principal.user.id, _author_name(principal), now()
        )
        deps.operation.audit(principal, "vip_doublepay_add", f"employee:{emp.id}",
              {"start": start.isoformat(), "end": end.isoformat(), "note": vip.note,
               "employee": emp.full_name})
        store.flush()
        return _vip_dict(vip, emp)


def delete_vip(deps: CalendarPorts, principal: Principal, vip_id: int) -> dict:
    """Убрать ВИП-период. Возвращает удалённую запись."""
    with deps.operation.transaction():
        store = deps.calendar
        vip = store.vip(vip_id)
        if vip is None:
            raise NotFound("Период не найден")
        data = _vip_dict(vip, store.employee(vip.employee_id))
        emp_id = vip.employee_id
        store.delete_vip(vip)
        deps.operation.audit(principal, "vip_doublepay_delete", f"employee:{emp_id}", data)
        return data
