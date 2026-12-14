"""Время запуска расчёта и итог последнего закрытого периода."""
from __future__ import annotations

import datetime as dt

from ..domain.types.entities import Period
from ..ports.calculations import ClosingReader


def now_utc() -> dt.datetime:
    """Системное время в composition root (7.1, v7.1/F-15): передаётся в use case'ы."""
    return dt.datetime.now(dt.UTC)


def last_closed_bank(reader: ClosingReader, emp_id: int) -> tuple[float | None, Period | None]:
    """Банк последнего закрытого периода — чтение из хранилища БЕЗ домена
    (RUL-CLOSED-PERIOD-IMMUTABLE): «сейчас» банк показывается только закрытым итогом."""
    closing = reader.last_closing(emp_id)
    if closing is None:
        return None, None
    minutes, period = closing
    return round(minutes / 60, 2), period
