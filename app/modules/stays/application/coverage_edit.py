"""Покрытие батлерами (§4.2, §4.5, §5): шаблоны, правка по дням, подбор и подмена, «добавить смену
в График». Изменяющие операции — с предпросмотром (§4.6). Роутер проверяет право эндпоинта
(``stays.assign``; чтение — ``stays.assign`` или ``stays.view``).
"""
from __future__ import annotations

import datetime as dt

from app.core.errors import Validation
from app.core.principal import Principal

from ..ports.coverage import Scope
from . import coverage, duty
from .coverage import Resources
from .coverage_forms import MAX_DAYS, AddShiftIn, DayIn, DaysIn, ScopeIn, TemplateIn
from .previewed import run_previewed


def _span(first: dt.date, last: dt.date) -> None:
    if last < first or (last - first).days + 1 > MAX_DAYS:
        raise Validation(f"Период — не больше {MAX_DAYS} дней")


def _target(p: ScopeIn) -> str:
    return f"reservation:{p.reservation_id}" if p.reservation_id else f"group:{p.group_id}"


def _may_overbook(principal: Principal) -> bool:
    return "stays.overbook" in principal.gate_permissions


def template(db: Resources, principal: Principal, payload: TemplateIn, *, preview_only: bool) -> dict:
    _span(payload.first, payload.last)

    def operation():
        plan = coverage.apply_template(db, payload.scope(), payload.kind, payload.butlers, payload.first,
                                       payload.last, payload.replace)
        db.store.audit(principal, "stays_coverage", _target(payload),
                       {"template": payload.kind, "butlers": payload.butlers, "replace": payload.replace,
                        "guest_ids": payload.guest_ids, "days": [[d.isoformat(), e] for d, e in plan]})
        return {"written": len(plan)}
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=(payload.first, payload.last), duty=db.duty)


def set_day(db: Resources, principal: Principal, payload: DayIn, *, preview_only: bool) -> dict:
    def operation():
        row = coverage.set_day(db, payload.scope(), payload.day, payload.employee_id, payload.overnight,
                               payload.comment)
        db.store.audit(principal, "stays_coverage", _target(payload),
                       {"day": payload.day.isoformat(), "employee_id": payload.employee_id, "guest_ids": payload.guest_ids})
        return {"line_id": row.id if row else None}
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=(payload.day, payload.day), duty=db.duty)


def set_days(db: Resources, principal: Principal, payload: DaysIn, *, preview_only: bool) -> dict:
    """Назначение по дням (§6 «по дням»): одна операция, один предпросмотр."""
    days = [(x.day, x.employee_id) for x in payload.days]

    def operation():
        n = coverage.set_days(db, payload.scope(), days)
        db.store.audit(principal, "stays_coverage", _target(payload),
                       {"days": [[d.isoformat(), e] for d, e in days], "guest_ids": payload.guest_ids})
        return {"written": n}
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=(min(d for d, _ in days), max(d for d, _ in days)), duty=db.duty)


def remove_line(db: Resources, principal: Principal, line_id: int, *, preview_only: bool) -> dict:
    row = db.store.line(line_id)
    window = (row.day, row.day) if row else None

    def operation():
        gone = coverage.delete_line(db, line_id)
        target = f"reservation:{gone.reservation_id}" if gone.reservation_id else f"group:{gone.group_id}"
        db.store.audit(principal, "stays_coverage", target,
                       {"removed": {"day": gone.day.isoformat(), "employee_id": gone.employee_id, "line_id": line_id}})
        return {"ok": True}
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=db.duty)


def _ids(raw: str) -> list[int]:
    try:
        return [int(x) for x in raw.split(",") if x.strip()]
    except ValueError:
        raise Validation("Гости — номера через запятую") from None


def candidates(db: Resources, day: dt.date, reservation_id: int | None, group_id: int | None, guest_ids: str) -> list[dict]:
    """Подбор батлеров на день: нагрузка, «знает гостя», «то же место»."""
    return coverage.candidates(db, day, Scope(reservation_id, group_id, frozenset(_ids(guest_ids))))


def replacements(db: Resources, first: dt.date, last: dt.date) -> list[dict]:
    _span(first, last)
    return coverage.replacement_list(db, first, last)


def add_shift(db: Resources, principal: Principal, payload: AddShiftIn) -> dict:
    """Смена Графика для батлера «вне смены»: два права, две записи журнала (§5)."""
    with db.store.transaction():
        shifts = duty.add_shift(
            db.writer, db.writer.permissions(principal), payload.employee_id, payload.day, payload.shift_type_id, principal,
        )
        intervals = [[start.isoformat(), end.isoformat()] for start, end in shifts]
        db.store.audit(principal, "schedule_manual_shift", f"employee:{payload.employee_id}",
                       {"date": payload.day.isoformat(), "shift_type_id": payload.shift_type_id, "shifts": intervals,
                        "via": "stays"})
        db.store.audit(principal, "stays_add_shift", f"employee:{payload.employee_id}",
                       {"date": payload.day.isoformat(), "shift_type_id": payload.shift_type_id})
        return {"ok": True}
