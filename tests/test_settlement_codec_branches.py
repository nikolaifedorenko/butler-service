"""Ветви кодека расчётных снимков (timesheet/adapters/settlement_codec.py):
моменты причины в строках разбираются в datetime, отложенный блок читается из словаря."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.adapters import settlement_codec as sc


def test_reason_parses_string_moments():
    step = next(iter(sc.R.ALL_STEPS))
    reason = sc._reason({"step": step, "code": "LATE", "data": {"expected_at": "2029-03-01T08:00:00+00:00"}})
    assert reason.data["expected_at"] == dt.datetime(2029, 3, 1, 8, 0, tzinfo=dt.UTC)


def test_deferred_from_dict():
    block = sc._deferred({"source_day": "2029-03-01", "tariff": "ДЯ", "minutes": 60})
    assert block.source_day == dt.date(2029, 3, 1) and block.minutes == 60
