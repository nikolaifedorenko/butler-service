"""Ветви управленческого табеля: половина месяца, перевод битых настроек в 409,
предшественник до начала календаря, несовместимые сохранённые границы."""
from __future__ import annotations

import datetime as dt
from unittest.mock import Mock

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict
from app.core.identity import User
from app.modules.timesheet.adapters.orm import EngineSettingsVersion
from app.modules.timesheet.adapters.settings_codec import to_payload
from app.modules.timesheet.application import mgmt_screen
from app.modules.timesheet.application.months import half_month_period, month_period
from app.modules.timesheet.composition import management_ports
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.domain.types.entities import Period


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def test_table_with_half_month_uses_half_period(db, admin):
    payload = to_payload(default_settings())
    payload["period_granularity"] = "half_month"
    ver = EngineSettingsVersion(valid_from=dt.date(2093, 3, 1), payload=payload,
                                note="половины", created_by_name="тест")
    db.add(ver)
    db.commit()
    try:
        data = mgmt_screen.table(management_ports(db), admin, 2093, 3, 1)
        assert data["granularity"] == "half_month" and data["half"] == 1
        assert data["period"] == {"start": "2093-03-01", "end": "2093-03-15"}
    finally:
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.id == ver.id))
        db.commit()


def test_blocking_predecessor_absent_before_calendar_start():
    ports = Mock()
    assert mgmt_screen._blocking_predecessor(Period(dt.date.min, dt.date.min), ports) is None
    ports.store.closed_periods.assert_not_called()


def test_saved_granularity_rejects_mixed_boundaries():
    ports = Mock()
    ports.store.closed_periods.return_value = (month_period(2026, 12), half_month_period(2026, 12, 1))
    with pytest.raises(Conflict, match="несовместимые границы"):
        mgmt_screen._saved_granularity(ports, month_period(2026, 12))


def test_saved_granularity_rejects_unknown_boundaries():
    ports = Mock()
    ports.store.closed_periods.return_value = (Period(dt.date(2026, 12, 5), dt.date(2026, 12, 10)),)
    with pytest.raises(Conflict, match="несовместимые границы"):
        mgmt_screen._saved_granularity(ports, month_period(2026, 12))


def test_context_wraps_broken_settings_in_conflict(db, monkeypatch):
    ports = Mock()
    ports.store.closed_periods.return_value = ()
    ports.settings.load.side_effect = ValueError("настройка сломана")
    monkeypatch.setattr("app.modules.timesheet.composition.engine_ports", lambda *args, **kwargs: ports)
    with pytest.raises(Conflict, match="настройка сломана"):
        mgmt_screen._context(management_ports(db), None, 2093, 3, None, None)


def test_table_wraps_late_settings_error_in_conflict(db, admin, monkeypatch):
    period = month_period(2093, 4)
    ports = Mock()
    ports.settings.load.side_effect = ValueError("повторно сломано")
    now = dt.datetime.now(dt.UTC)
    monkeypatch.setattr(mgmt_screen, "_context", lambda *args, **kwargs: (now, ports, "month", period, [], True))
    with pytest.raises(Conflict, match="повторно сломано"):
        mgmt_screen.table(management_ports(db), admin, 2093, 4)
