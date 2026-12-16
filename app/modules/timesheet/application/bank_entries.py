"""Ручные корректировки банка часов сотрудника: добавить (+/−) с причиной и отменить."""
from __future__ import annotations

from pydantic import BaseModel

from app.core.errors import NotFound, Validation
from app.core.principal import Principal
from app.core.time import local_date, now, utc_iso

from ..ports.calculations import AdjustmentRow, BankEntries, ClosingReader, NewAdjustment
from . import bank_adjustment
from .dates import parse_date
from .engine_common import last_closed_bank, now_utc


def adjustment_dict(a: AdjustmentRow) -> dict:
    return {"id": a.id, "hours": a.hours, "date": a.effective_date.isoformat(),
            "note": a.note or "", "author": a.author_name or "",
            "reason_code": a.reason_code or "",
            "created_at": utc_iso(a.created_at, "minutes") or ""}


def bank_as_of(reader: ClosingReader, employee_id: int) -> float:
    """Банк = итог последнего ЗАКРЫТОГО периода (чтение из хранилища без домена,
    RUL-CLOSED-PERIOD-IMMUTABLE); «живой» предварительный банк — в Управленческом табеле."""
    hours, _period = last_closed_bank(reader, employee_id)
    return hours if hours is not None else 0.0


def _author_name(principal: Principal) -> str:
    if principal.employee:
        return principal.employee.display_name
    return principal.user.username


class BankAdjustIn(BaseModel):
    hours: float                   # со знаком: +4 добавить, -8 списать
    date: str | None = None     # с какой даты учитывается (по умолчанию сегодня)
    note: str = ""                 # «почему» — обязательное пояснение
    reason_code: str = "manual"    # "OPENING_SEED" — посев начального банка (v7.1/R37)


def adjust[Row: AdjustmentRow](store: BankEntries[Row], principal: Principal, employee_id: int, payload: BankAdjustIn) -> dict:
    """Ручная корректировка банка часов (+/−) с автором, датой и причиной."""
    with store.transaction():
        if not store.employee_exists(employee_id):
            raise NotFound("Сотрудник не найден")
        hours = round(payload.hours, 2)
        seed = (payload.reason_code or "manual").strip() == "OPENING_SEED"
        if hours == 0 and not seed:
            raise Validation("Часы корректировки не могут быть нулевыми")
        if not payload.note.strip():
            raise Validation("Укажите причину корректировки — она попадёт в историю")
        eff = parse_date(payload.date) or local_date()
        # Порядок как при закрытии периода: настройки, сотрудник, затем чтение состояния.
        ports = store.engine(principal, now_utc())
        ports.store.lock_period_settings()
        store.lock(employee_id)
        # точка ввода корректировок (7.2, v7.1/R37): посев — только первый период;
        # закрытый период — только через пересчёт
        # отказ (ApplicationError) общий обработчик переводит в 409
        bank_adjustment.validate_adjustment_entry(str(employee_id), eff,
                                                  payload.reason_code or "manual",
                                                  ports)
        data = NewAdjustment(employee_id=employee_id, hours=hours, effective_date=eff,
                             note=payload.note.strip(), reason_code=(payload.reason_code or "manual"),
                             author_id=principal.user.id,
                             author_name=_author_name(principal), created_at=now())
        adj = store.add(data)
        store.audit(principal, "bank_adjust", f"employee:{employee_id}",
                    {"hours": hours, "date": eff.isoformat(), "note": adj.note})
        store.flush()      # номер корректировки нужен ответу
        return {"ok": True, "adjustment": adjustment_dict(adj),
                "bank_now": bank_as_of(store, employee_id)}


def delete_adjustment[Row: AdjustmentRow](store: BankEntries[Row], principal: Principal, employee_id: int, adjustment_id: int) -> float:
    """Отменить корректировку. Возвращает банк сотрудника после отмены."""
    with store.transaction():
        store.lock(employee_id)
        adj = store.find(adjustment_id)
        if not adj or adj.employee_id != employee_id:
            raise NotFound("Корректировка не найдена")
        data = adjustment_dict(adj)
        store.delete(adj)
        store.audit(principal, "bank_adjust_delete", f"employee:{employee_id}", data)
        store.flush()
        return bank_as_of(store, employee_id) if store.employee_exists(employee_id) else 0.0
