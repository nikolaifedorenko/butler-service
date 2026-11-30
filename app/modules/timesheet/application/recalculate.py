"""recalculate (7.2, v7/R28): только ПОСЛЕДНИЙ закрытый период; запрещён, если следующий
уже закрыт. Старт — с исходных ClosingInputs; отметки, Табель и корректировки
перечитываются свежими; сохранение ЗАМЕНЯЕТ результат, банк, переносы и снимок флагов;
ClosingInputs не перезаписываются; исчезнувшие переносы удаляются из входа следующего
периода (save_deferred заменяет).

check_recalculate — предпроверка «всё или ничего»: те же
шаги без блокировки и записи."""
from __future__ import annotations

import datetime as dt

from ..domain.types.entities import Period
from ..ports.engine import EnginePorts
from ..ports.settlement_store import ClosingBoundsMismatchError
from ._pipeline import run_pipeline
from .calendar_periods import next_period, require_matching_granularity
from .employment import require_effective
from .errors import PeriodConfigurationMismatchError, PeriodNotClosedError, RecalculationForbiddenError
from .load_inputs import load_inputs
from .period_view import PeriodView


def _compute(employee_id: str, period: Period, now: dt.datetime, ports: EnginePorts):
    state = ports.store.period_state(employee_id, period)
    if not state.closed:
        raise PeriodNotClosedError(f"{employee_id}:{period.start}")
    if state.next_closed:
        raise RecalculationForbiddenError(f"{employee_id}:{period.start}")
    try:
        frozen = ports.store.closing_inputs(employee_id, period)
    except ClosingBoundsMismatchError as exc:
        raise PeriodConfigurationMismatchError from exc
    if frozen is None:
        raise PeriodNotClosedError(f"{employee_id}:{period.start}")
    inp = load_inputs(employee_id, period, ports, frozen=frozen)
    require_matching_granularity(period, inp.st.period_granularity)
    return frozen, inp, run_pipeline(inp, now, "close")


def check_recalculate(employee_id: str, period: Period, now: dt.datetime,
                      ports: EnginePorts) -> PeriodView:
    """Пересчитался бы период: тот же расчёт, что recalculate, ничего не сохраняется."""
    employment = ports.employment.employment(employee_id, period)
    require_effective(employee_id, period, employment)
    return _compute(employee_id, period, now, ports)[2]


def recalculate(employee_id: str, period: Period, now: dt.datetime,
                ports: EnginePorts) -> PeriodView:
    employment = ports.employment.employment(employee_id, period)
    require_effective(employee_id, period, employment)
    with ports.unit_of_work():
        # вход и сохранение — под блокировкой сотрудника, как в close_period (TOCTOU)
        ports.store.lock_period_settings()
        ports.store.lock_employee(employee_id)
        frozen, inp, view = _compute(employee_id, period, now, ports)
        try:
            ports.store.save_result(employee_id, period, view.settle, view.flags,
                                    frozen, inp.st.versions, inp.st.step_minutes)
        except ClosingBoundsMismatchError as exc:
            raise PeriodConfigurationMismatchError from exc
        ports.bank_write.save_closing_bank(employee_id, period, view.settle.bank_closed_minutes)
        ports.carry_over.save_deferred(
            employee_id, next_period(period, inp.st.period_granularity),
            view.settle.deferred_blocks)
    return view
