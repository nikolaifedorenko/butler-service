"""Ветви пересчёта при записи (timesheet/application/recalculate.py): несовпадение
границ при сохранении результата — PeriodConfigurationMismatchError."""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.modules.timesheet.adapters.sql_closings import ClosingBoundsMismatchError
from app.modules.timesheet.application import recalculate as rc
from app.modules.timesheet.application.errors import PeriodConfigurationMismatchError
from app.modules.timesheet.application.months import month_period
from app.modules.timesheet.domain.types.entities import Employment

NOW = dt.datetime(2029, 3, 10, 12, 0, tzinfo=dt.UTC)
PERIOD = month_period(2029, 3)


def test_recalculate_wraps_save_bounds_mismatch(monkeypatch):
    view = SimpleNamespace(settle=SimpleNamespace(bank_closed_minutes=0, deferred_blocks=[]), flags=[])
    inp = SimpleNamespace(st=SimpleNamespace(period_granularity="month", versions=[], step_minutes=15))
    monkeypatch.setattr(rc, "_compute", lambda *a, **k: (object(), inp, view))

    @contextmanager
    def uow():
        yield

    def boom(*a, **k):
        raise ClosingBoundsMismatchError("границы")

    ports = SimpleNamespace(
        employment=SimpleNamespace(employment=lambda e, p: Employment(dt.date(1900, 1, 1), None)),
        unit_of_work=uow,
        store=SimpleNamespace(lock_period_settings=lambda: None, lock_employee=lambda e: None,
                              save_result=boom),
        bank_write=SimpleNamespace(save_closing_bank=lambda *a, **k: None),
        carry_over=SimpleNamespace(save_deferred=lambda *a, **k: None),
    )
    with pytest.raises(PeriodConfigurationMismatchError):
        rc.recalculate("7", PERIOD, NOW, ports)
