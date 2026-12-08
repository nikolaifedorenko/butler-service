"""Ветви помощников Графика (timesheet/application/schedule_helpers.py): правила
с битыми значениями (число → дефолт, None → дефолт, строка как есть), разбор
«ЧЧ:ММ» (валидный, мусор, нецелые минуты)."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.application import schedule_helpers as sh


def test_coerce_rules_falls_back_on_bad_values():
    out = sh.coerce_rules({"timeoff_default_hours": "abc", "photo_max_mb": None,
                           "photo_retention_days": "7.5"})
    assert out["timeoff_default_hours"] == 8        # не число → дефолт
    assert out["photo_max_mb"] == 12                # None → дефолт
    assert out["photo_retention_days"] == 7         # float-строка → int
    assert out["video_max_mb"] == 50                # не задано → дефолт


def test_parse_hhmm_variants():
    assert sh.parse_hhmm("14:30") == (14, 30)
    assert sh.parse_hhmm("мусор") == (0, 0)
    assert sh.parse_hhmm("14:xx") == (0, 0)
    assert sh.parse_hhmm("14:30:15") == (0, 0)      # лишняя часть


def test_at_builds_local_datetime():
    out = sh.at(dt.date(2029, 3, 10), "08:00", plus_days=1)
    assert out == dt.datetime(2029, 3, 11, 8, 0)
