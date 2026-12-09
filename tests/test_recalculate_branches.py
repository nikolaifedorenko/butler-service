"""Ветви пересчёта (timesheet/application/recalculate.py): закрытие без замороженных
входов — «период не закрыт»."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.timesheet.application import recalculate as rc
from app.modules.timesheet.application.months import month_period

NOW = dt.datetime(2029, 3, 10, 12, 0, tzinfo=dt.UTC)


def test_compute_rejects_missing_frozen_inputs():
    store = SimpleNamespace(period_state=lambda e, p: SimpleNamespace(closed=True, next_closed=False),
                            closing_inputs=lambda e, p: None)
    ports = SimpleNamespace(store=store)
    with pytest.raises(rc.PeriodNotClosedError):
        rc._compute("7", month_period(2029, 2), NOW, ports)
