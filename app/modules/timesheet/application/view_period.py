"""view_period (7.1–7.2): закрытый период — чтение сохранённых SettleResult и снимка
FlagsResult без пересчёта (RUL-CLOSED-PERIOD-IMMUTABLE); незакрытый — живой расчёт
mode="view", ничего не сохраняется; отклонение при незакрытом предшественнике
(RUL-VIEW-AFTER-PREVIOUS) и вне трудоустройства (v7.1/R35)."""
from __future__ import annotations

import datetime as dt

from ..domain.types.entities import Period
from ..ports.engine import EnginePorts
from ..ports.settlement_store import ClosingBoundsMismatchError, SnapshotDecodeError
from ._pipeline import run_pipeline
from .employment import require_effective
from .errors import (
    PeriodConfigurationMismatchError,
    PreviousPeriodNotClosedError,
    PreviousPeriodReason,
    StoredResultCorruptError,
)
from .load_inputs import load_inputs
from .period_view import PeriodView


def view_period(employee_id: str, period: Period, now: dt.datetime,
                ports: EnginePorts) -> PeriodView:
    employment = ports.employment.employment(employee_id, period)
    require_effective(employee_id, period, employment)
    state = ports.store.period_state(employee_id, period)
    days = tuple(ports.timesheet.days(employee_id, period))
    if state.closed:
        try:
            saved = ports.store.load_result(employee_id, period)
        except ClosingBoundsMismatchError as exc:
            raise PeriodConfigurationMismatchError from exc
        except SnapshotDecodeError as exc:
            raise StoredResultCorruptError(str(exc)) from exc
        if saved is None:
            # Контракт порта — tuple | None: closed=True без сохранённой строки
            # (гонка с удалением, рассинхрон хранилища). Типизированный отказ (409)
            # вместо слепого saved[0] → TypeError → 500.
            raise StoredResultCorruptError(
                f"отсутствует ({employee_id}, период с {period.start})")
        return PeriodView(saved[0], saved[1], employment, days)
    if not state.previous_closed and not state.opening_bank_set:
        reason: PreviousPeriodReason = "previous"
        if employment.start >= period.start:
            reason = "employment_gap" if state.has_earlier_closing else "opening_bank"
        raise PreviousPeriodNotClosedError(f"{employee_id}:{period.start}", reason=reason)
    return run_pipeline(load_inputs(employee_id, period, ports), now, "view")
