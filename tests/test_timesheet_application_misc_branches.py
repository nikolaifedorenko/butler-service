"""Ветви экрана присутствия, расстановки и закрытия: сбой настроек — Conflict;
смена вне окна пропускается; несовпадение границ закрытия — PeriodConfigurationMismatch."""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.core.errors import Conflict
from app.modules.timesheet.adapters.sql_screens import SqlScreenReader
from app.modules.timesheet.application import presence_screen, roster
from app.modules.timesheet.application.close_period import close_period
from app.modules.timesheet.application.errors import PeriodConfigurationMismatchError
from app.modules.timesheet.application.months import month_period
from app.modules.timesheet.domain.types.entities import Employment

NOW = dt.datetime(2029, 3, 10, 12, 0, tzinfo=dt.UTC)
PERIOD = month_period(2029, 3)


def test_presence_board_wraps_settings_failure(db, monkeypatch):
    monkeypatch.setattr(presence_screen, "settings_for_now",
                        lambda now, ports: (_ for _ in ()).throw(ValueError("битые настройки")))
    with pytest.raises(Conflict, match="битые настройки"):
        presence_screen.board(SqlScreenReader(db), SimpleNamespace())


def test_roster_skips_shift_outside_window():
    outside = SimpleNamespace(employee_id="7",
                              start_utc=dt.datetime(2029, 2, 20, 8, 0, tzinfo=dt.UTC),
                              end_utc=dt.datetime(2029, 2, 20, 16, 0, tzinfo=dt.UTC))
    ports = SimpleNamespace(
        shift=SimpleNamespace(shifts_for=lambda ids, period: [outside]),
        absence=SimpleNamespace(absences_for=lambda ids, period: []),
        timesheet=SimpleNamespace(codes_for=lambda ids, period: {}),
    )
    assert roster.roster([7], dt.date(2029, 3, 1), dt.date(2029, 3, 31), ports) == {}


def test_close_period_wraps_closing_bounds_mismatch(db, monkeypatch):
    from app.modules.timesheet.adapters.sql_closings import ClosingBoundsMismatchError

    view = SimpleNamespace(settle=SimpleNamespace(bank_closed_minutes=0, deferred_blocks=[]), flags=[])
    inp = SimpleNamespace(snapshot=None, st=SimpleNamespace(period_granularity="month", versions=[],
                                                            step_minutes=15))
    monkeypatch.setattr("app.modules.timesheet.application.close_period._compute",
                        lambda *a, **k: (inp, view))
    monkeypatch.setattr("app.modules.timesheet.application.close_period._require_right",
                        lambda *a, **k: None)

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
        close_period("7", PERIOD, NOW, ports)
