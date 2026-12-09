"""Ветви адаптера настроек (timesheet/adapters/sql_settings.py): конец периода
модификатора по гранулярности (месяц/половина), модификатор с периодом вне окна
отсеивается."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.adapters import sql_settings as ss
from app.modules.timesheet.adapters.orm import DayModifier
from app.modules.timesheet.domain.types.entities import Period

MARCH = Period(dt.date(2029, 3, 1), dt.date(2029, 3, 31))


def test_period_end_by_granularity():
    assert ss._period_end(dt.date(2029, 3, 16), "month") == dt.date(2029, 3, 31)
    assert ss._period_end(dt.date(2029, 3, 1), "half_month") == dt.date(2029, 3, 15)
    assert ss._period_end(dt.date(2029, 3, 1), "month") == dt.date(2029, 3, 31)
    assert ss._period_end(dt.date(2029, 3, 10), "month") == dt.date(2029, 3, 31)


def test_modifier_with_period_outside_window_is_skipped(db):
    """Модификатор, начатый в прошлой половине месяца, в окне месяца не действует."""
    db.add(DayModifier(name="double_overtime", value="1", date=None,
                       period_start=dt.date(2029, 2, 16)))
    db.flush()
    try:
        assert ss._modifier_rows(db, MARCH, "half_month") == []
    finally:
        db.rollback()
