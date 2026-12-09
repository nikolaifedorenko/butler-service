"""Ветви «добавить смену из Шахматки» (timesheet/application/schedule_view.py):
отказы дня и домена — одним типом с понятным текстом."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.timesheet.application import schedule_view as sv


def test_add_preset_shift_wraps_refusals(monkeypatch):
    monkeypatch.setattr(sv, "preset_shifts", lambda *args: [])
    ports = SimpleNamespace()
    monkeypatch.setattr(sv, "save_schedule_day",
                        lambda *a, **k: (_ for _ in ()).throw(
                            sv.ScheduleDayNotEditableError("7", dt.date(2029, 3, 10))))
    with pytest.raises(sv.ScheduleInputError, match="нельзя править"):
        sv.add_preset_shift("7", SimpleNamespace(), None, ports)
    monkeypatch.setattr(sv, "save_schedule_day",
                        lambda *a, **k: (_ for _ in ()).throw(sv.DomainError("бито")))
    with pytest.raises(sv.ScheduleInputError, match="не прошла проверку"):
        sv.add_preset_shift("7", SimpleNamespace(), None, ports)
