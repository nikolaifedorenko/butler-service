"""Вкладка «Табель» (16.5): первичный документ — код дня и информационный план строки.

Запись проверяется ТЕМИ ЖЕ доменными функциями через ``timesheet_edit.save_timesheet_day``
(v7.1/F-16): код существует в CFG-DAY-CODES; carries_hours = Да ⇒ план задан, > 0 и кратен
15; carries_hours = Нет ⇒ часы запрещены; для значения с часами есть строка CFG-WINDOWS.
Редактируемость: незакрытый период — свободно; последний закрытый — с предупреждением
«изменения попадут в результат только через пересчёт»; более ранние закрытые — только
чтение. После сохранения дня D — перегенерация Графика дня D (16.3). Пересчёт часов не
запускается (16.1 п.2).

Циклы графика — инструмент заполнения Табеля."""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transactional
from app.core.errors import ServiceError, Validation
from app.modules.people.application import Employee, employed_on, periods_of

from ..adapters.orm import TabelDay
from ..adapters.sql_settings import SqlSettingsAdapter
from ..domain.types.entities import Period
from ..domain.types.errors import DomainError
from . import timesheet_edit
from .bulk import NothingWritten, all_or_nothing
from .engine_common import (
    engine_ports,
    lock_employee_inputs,
    now_utc,
    period_employees,
)
from .errors import ApplicationError
from .months import month_period
from .period_params import ensure_period
from .schedule_helpers import employment_store
from .schedule_view import rebuild_generated_for_days, rebuild_generated_schedule
from .tabel_fill import fill_timesheet_from_cycles
from .tabel_view import grid_period
from .texts import error_text


def _settings(db: Session, period: Period):
    # повреждённые настройки — ConfigError: общий обработчик отвечает 409
    return SqlSettingsAdapter(db).load(period)


def ports(db: Session, principal: Principal | None):
    return engine_ports(db, principal, now_utc())


class CellIn(BaseModel):
    employee_id: int
    date: dt.date
    code: str = ""             # "" — очистить ячейку
    hours: float = 0
    note: str = ""


class BulkIn(BaseModel):
    employee_ids: list[int]
    dates: list[dt.date]
    code: str = ""
    hours: float = 0
    note: str = ""          # как у ячейки: непустое — в каждую ячейку, пустое — не трогает


def _apply_cell(db: Session, principal: Principal, emp_id: int, day: dt.date, code: str,
                hours: float, note: str, *, rebuild: bool = True) -> str | None:
    """Запись одной ячейки Табеля.

    `rebuild=False` — массовый режим: График перегенерирует
    вызывающий код один раз на затронутый месяц, поэтому `manual_shifts_dropped`
    здесь пуст, а удалённые ручные смены собирает пакетная перегенерация.
    """
    p = ports(db, principal)
    minutes = int(round(hours * 60)) if code else None
    try:
        outcome = timesheet_edit.save_timesheet_day(str(emp_id), day, code.strip(), minutes, p,
                                                    rebuild=rebuild)
    except ValueError as exc:
        # отказы расчёта (ApplicationError → 409, DomainError → 422) переводит общий
        # обработчик; ValueError — ошибка разбора входных значений
        raise Validation(str(exc)) from exc
    row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp_id, TabelDay.date == day))
    if row is not None and note:
        row.note = note[:255]
    audit(db, principal, "tabel_cell", f"employee:{emp_id}",
          {"date": day.isoformat(), "after": f"{code} {hours:g}" if code else None,
           "manual_dropped": [d_.isoformat() for d_ in outcome.manual_shifts_dropped]})
    warning = None
    if outcome.needs_recalculate:
        warning = "Период закрыт — изменения попадут в результат только через пересчёт"
    if outcome.manual_shifts_dropped:
        warning = (warning + "; " if warning else "") + \
            "Ручные смены удалены: код дня больше не принимает коды УТ"
    return warning


@transactional
def put_cell(db: Session, principal: Principal, payload: CellIn) -> str | None:
    """Записать ячейку Табеля. Возвращает предупреждение для пользователя либо ``None``."""
    return _apply_cell(db, principal, payload.employee_id, payload.date, payload.code,
                       payload.hours, payload.note)


def bulk(db: Session, principal: Principal, payload: BulkIn) -> dict:
    """Одно значение во много ячеек: записываются все либо ни одной."""
    if len(payload.employee_ids) > 500 or len(payload.dates) > 366:
        raise Validation("Слишком большой запрос (максимум 500 сотрудников и 366 дат)")
    return all_or_nothing(db, lambda: _bulk(db, principal, payload))


def _bulk(db: Session, principal: Principal, payload: BulkIn) -> dict:
    warns: set[str] = set()
    errors: list[dict] = []
    cells = len(payload.dates) * len(payload.employee_ids)
    if payload.dates:
        lock_employee_inputs(db, payload.employee_ids)
    # записанные дни по сотрудникам: График перегенерируется ОДИН раз на затронутый
    # месяц после всей массовки, а не на каждую ячейку (500×366 ячеек иначе делали сотни тысяч DELETE+INSERT generated-строк)
    touched: dict[int, list[dt.date]] = {}
    for d in payload.dates:
        for eid in payload.employee_ids:
            try:
                w = _apply_cell(db, principal, eid, d, payload.code, payload.hours,
                                payload.note, rebuild=False)
                if w:
                    warns.add(w)
                touched.setdefault(eid, []).append(d)
            except ServiceError as exc:
                errors.append({"employee_id": eid, "date": d.isoformat(), "detail": exc.detail})
            except (DomainError, ApplicationError) as exc:
                errors.append({"employee_id": eid, "date": d.isoformat(), "detail": error_text(exc)})
    if errors:
        raise NothingWritten({"ok": False, "cells": cells, "written": 0, "warnings": [],
                              "errors": errors})
    for eid, days in touched.items():
        outcome = rebuild_generated_for_days(str(eid), days, ports(db, principal))
        if outcome.manual_dropped:
            warns.add("Ручные смены удалены: код дня больше не принимает коды УТ")
    return {"ok": True, "cells": cells, "written": cells, "warnings": sorted(warns), "errors": []}


class FillIn(BaseModel):
    year: int
    month: int
    employee_ids: list[int] | None = None
    overwrite: bool = False      # True — перезаписывать немарочные ячейки


@transactional
def fill(db: Session, principal: Principal, payload: FillIn) -> dict:
    """Циклы графика заполняют Табель (инструмент ввода); График
    перегенерируется из Табеля (16.3). Закрытые периоды не трогаются (16.5)."""
    ensure_period(payload.year, payload.month)
    period = month_period(payload.year, payload.month)
    st = _settings(db, period)
    p = ports(db, principal)
    found = period_employees(db, period.start, period.end, payload.employee_ids, for_update=True)
    locks = timesheet_edit.lock_states([str(e.id) for e in found], period.start, p)
    emps = [e for e in found if locks[str(e.id)] != "locked"]
    res = fill_timesheet_from_cycles(db, emps, period.start, period.end, st,
                                     payload.overwrite, principal.user.id)
    for e in emps:
        rebuild_generated_schedule(str(e.id), period, p)
    audit(db, principal, "tabel_fill_from_cycles", f"{payload.year}-{payload.month:02d}",
          {"employees": len(emps), "overwrite": payload.overwrite,
           **{k: res[k] for k in ("written", "skipped")}})
    return res


def _period_of(db: Session, year: int, month: int, half: int | None) -> Period:
    """Период экрана: месяц либо половина месяца (настройка period_granularity, v7.1/R36)."""
    mode = _settings(db, month_period(year, month)).period_granularity
    return grid_period(year, month, half, mode)


def _uncovered(db: Session, emps: list[Employee], period: Period) -> list[dict]:
    """Дни трудоустройства периода без строки Табеля.

    Табель обязан покрывать период (RUL-TIMESHEET-COVERS-PERIOD): пока есть пропуски,
    расчёт УТ не запустится. Список возвращается интерфейсу, чтобы «Сбросить» не
    выглядел «успешным», оставив дыры.
    """
    if not emps:
        return []
    rows = db.execute(select(TabelDay.employee_id, TabelDay.date).where(
        TabelDay.employee_id.in_([e.id for e in emps]), TabelDay.date >= period.start,
        TabelDay.date <= period.end)).all()
    have = {(eid, day) for eid, day in rows}
    out: list[dict] = []
    store = employment_store(db)
    for e in emps:
        emp_periods = periods_of(store, e.id)
        day = period.start
        while day <= period.end:
            if employed_on(emp_periods, day) and (e.id, day) not in have:
                out.append({"employee_id": e.id, "employee": e.display_name,
                            "date": day.isoformat()})
            day += dt.timedelta(days=1)
    return out


class ResetIn(BaseModel):
    year: int
    month: int
    half: int | None = None
    employee_ids: list[int] | None = None   # пусто — весь период по всем сотрудникам


@transactional
def reset(db: Session, principal: Principal, payload: ResetIn) -> dict:
    """«Сбросить»: убрать РУЧНЫЕ коды периода
    и вернуть автозаполнение Табеля из циклов.

    Табель — первичный документ: он заполняется из настроек сотрудника (циклов блоков),
    а ручная правка ячейки помечается `source="manual"` и автозаполнением больше не
    перезаписывается. «Сбросить» удаляет именно ручные строки периода и заново запускает
    заполнение из циклов, после чего График перегенерируется из Табеля (16.3).

    Границы — как у «Заполнить из циклов»:
    * закрытые периоды не трогаются: сотрудник с `lock_state == "locked"` пропускается
      и возвращается в `locked_skipped` (RUL-CLOSED-PERIOD-IMMUTABLE);
    * дни вне трудоустройства не заполняются (RUL-EMPLOYMENT-PERIOD);
    * если после сброса день остался пустым (цикл не даёт значения: нет строки
      CFG-WINDOWS либо отрезки дня одним значением непредставимы), день возвращается
      в `uncovered` — ячейку нужно заполнить вручную, иначе расчёт не запустится.

    Пересчёт часов не запускается (16.1 п.2): итоги периода обновятся при чтении УТ.
    """
    ensure_period(payload.year, payload.month)
    period = _period_of(db, payload.year, payload.month, payload.half)
    st = _settings(db, period)
    p = ports(db, principal)
    emps: list[Employee] = []
    locked: list[int] = []
    found = period_employees(db, period.start, period.end, payload.employee_ids, for_update=True)
    locks = timesheet_edit.lock_states([str(e.id) for e in found], period.start, p)
    for e in found:
        if locks[str(e.id)] == "locked":
            locked.append(e.id)
        else:
            emps.append(e)
    ids = [e.id for e in emps]
    manual: list[TabelDay] = list(db.scalars(select(TabelDay).where(
        TabelDay.employee_id.in_(ids), TabelDay.date >= period.start,
        TabelDay.date <= period.end, TabelDay.source == "manual"))) if ids else []
    cleared = [{"employee_id": r.employee_id, "date": r.date.isoformat(), "code": r.code,
                "hours": round(r.plan_minutes / 60, 2), "note": r.note or ""} for r in manual]
    for r in manual:
        db.delete(r)
    db.flush()                                     # заполнение не должно видеть ручные строки
    res = fill_timesheet_from_cycles(db, emps, period.start, period.end, st, False,
                                     principal.user.id)
    dropped: list[str] = []
    for e in emps:
        outcome = rebuild_generated_schedule(str(e.id), period, p)
        dropped += [f"{e.display_name} {d:%d.%m}" for d in outcome.manual_dropped]
    uncovered = _uncovered(db, emps, period)
    audit(db, principal, "tabel_reset",
          f"{payload.year}-{payload.month:02d}" + (f"-h{payload.half}" if payload.half else ""),
          {"employees": len(emps), "cleared": len(cleared), "written": res["written"],
           "locked_skipped": locked, "uncovered": len(uncovered),
           "manual_shifts_dropped": dropped})
    return {"ok": True, "cleared": len(cleared), "cells": cleared[:80],
            "written": res["written"], "skipped": res["skipped"],
            "warnings": res["warnings"], "uncovered": uncovered[:80],
            "uncovered_total": len(uncovered), "locked_skipped": locked,
            "manual_shifts_dropped": dropped}
