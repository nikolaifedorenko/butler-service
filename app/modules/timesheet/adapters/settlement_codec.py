"""Восстановление сохранённых SettleResult/FlagsResult из JSON-словарей (7.2: чтение
закрытого периода из хранилища без пересчёта)."""
from __future__ import annotations

import datetime as dt

from ..domain.codes_registry import reason_codes as R
from ..domain.types.entities import DeferredBlock
from ..domain.types.results import Cut, DayCard, Flag, FlagsResult, Reason, SettleResult
from ..ports.settlement_store import SnapshotDecodeError

_REASON_MINUTE_FIELDS = {
    R.OPENING_ROUNDED: ("before_minutes", "after_minutes", "delta_minutes", "old_step_minutes", "new_step_minutes"),
    R.PLAN_EQUALS_FACT: ("plan_before", "plan_after"),
    R.UNPAID_CREDITED: ("taken_minutes", "credited_minutes"),
    R.CODE_PLACED: ("minutes",),
    R.NO_RECEIVER: ("minutes",),
    R.BANK_APPLIED: ("before", "used", "after", "debt_before", "debt_after"),
    R.CODE_CUT: ("taken_minutes", "paid_minutes"),
    R.RESIDUAL_CARRIED: ("residual_minutes", "bank_before", "bank_after"),
}


def _date(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def _dt(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value)


def _minutes(value: object) -> int:
    if type(value) is not int:
        raise SnapshotDecodeError("повреждён: минуты расчёта должны быть целыми числами")
    return value


def _tariff_minutes(row: dict[str, object]) -> dict[str, int]:
    return {tariff: _minutes(minutes) for tariff, minutes in row.items()}


def _reason(d: dict) -> Reason:
    data = dict(d["data"])
    for key in _REASON_MINUTE_FIELDS.get(d["code"], ()):
        _minutes(data[key])
    for key in ("day", "source_day", "placed_day"):
        if isinstance(data.get(key), str):
            data[key] = _date(data[key])
    for key in ("expected_at", "actual_at", "first_presence_at"):
        if isinstance(data.get(key), str):
            data[key] = _dt(data[key])
    if d["step"] not in R.ALL_STEPS:
        # Не assert: он исчезает под python -O (битые данные молча проходят), а без -O
        # даёт AssertionError → 500. Путь горячий — каждое чтение закрытого периода
        # (7.2, RUL-CLOSED-PERIOD-IMMUTABLE). Типизированный отказ состояния → 409.
        raise SnapshotDecodeError(f"повреждён: неизвестный шаг расчёта «{d['step']}»")
    return Reason(d["step"], d["code"], data)


def _card(d: dict) -> DayCard:
    return DayCard(_date(d["day"]), d["timesheet_value"], _minutes(d["plan_minutes"]),
                   _minutes(d["full_fact_minutes"]), _minutes(d["work_minutes"]), _minutes(d["overtime_minutes"]),
                   _minutes(d["debt_minutes"]), _tariff_minutes(d["codes"]), d["pays_overtime"],
                   d["plan_equals_fact_applied"])


def _cut(d: dict) -> Cut:
    return Cut(_date(d["source_day"]),
               _date(d["placed_day"]) if d["placed_day"] else None,
               d["tariff"], _minutes(d["taken_minutes"]), _minutes(d["paid_minutes"]))


def _deferred(d: dict) -> DeferredBlock:
    return DeferredBlock(_date(d["source_day"]), d["tariff"], _minutes(d["minutes"]))


def result_from_dict(d: dict) -> SettleResult:
    return SettleResult(
        cards=tuple(_card(c) for c in d["cards"]),
        mgmt_timesheet={_date(day): _tariff_minutes(row) for day, row in d["mgmt_timesheet"].items()},
        bank_open_minutes=_minutes(d["bank_open_minutes"]),
        bank_open_normalized_minutes=_minutes(d["bank_open_normalized_minutes"]),
        bank_adjustments_minutes=_minutes(d["bank_adjustments_minutes"]),
        bank_closed_minutes=_minutes(d["bank_closed_minutes"]),
        credited_to_bank_minutes=_minutes(d["credited_to_bank_minutes"]),
        paid_with_bank_minutes=_minutes(d["paid_with_bank_minutes"]),
        total_debt_minutes=_minutes(d["total_debt_minutes"]),
        residual_debt_minutes=_minutes(d["residual_debt_minutes"]),
        cuts=tuple(_cut(c) for c in d["cuts"]),
        deferred_blocks=tuple(_deferred(b) for b in d["deferred_blocks"]),
        exceptions=tuple(_reason(r) for r in d["exceptions"]),
        trace=tuple(_reason(r) for r in d["trace"]))


def _flag(d: dict) -> Flag:
    data = dict(d["data"])
    for key in ("expected_at", "actual_at", "first_presence_at"):
        if isinstance(data.get(key), str):
            data[key] = _dt(data[key])
    for key in ("shift_segments", "absence_intervals"):
        if key in data:
            data[key] = tuple((_dt(s), _dt(e)) for s, e in data[key])
    return Flag(_date(d["day"]), d["code"], data)


def flags_from_dict(d: dict) -> FlagsResult:
    return FlagsResult(tuple(_flag(f) for f in d["flags"]))
