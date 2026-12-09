"""Ветви адаптера Графика (timesheet/adapters/sql_schedule.py): проверки порядка
и длины смены/отсутствия, пакетные запросы с пустым списком сотрудников,
удаление отсутствия без записи."""
from __future__ import annotations

import datetime as dt

import pytest

from app.core.time import TZ
from app.modules.timesheet.adapters import sql_schedule as ss
from app.modules.timesheet.adapters.orm import ScheduleAbsence, ScheduleShift
from app.modules.timesheet.application.months import month_period
from app.modules.timesheet.domain.types.errors import ConfigError

BAD_ID = 10**9 + 7
AT = dt.datetime(2029, 3, 1, 8, 0, tzinfo=dt.UTC)


def test_validate_shift_rejects_inverted_interval():
    row = ScheduleShift(employee_id=1, date=dt.date(2029, 3, 1),
                        start_utc=AT + dt.timedelta(hours=6), end_utc=AT)
    with pytest.raises(ConfigError, match="CHK-SHIFT-ORDER"):
        ss._validate_shift(row)


def test_validate_absence_rejects_inverted_and_too_long():
    inverted = ScheduleAbsence(employee_id=1, start_utc=AT + dt.timedelta(hours=2), end_utc=AT)
    with pytest.raises(ConfigError, match="CHK-ABSENCE-ORDER"):
        ss._validate_absence(inverted)
    long = ScheduleAbsence(employee_id=1, start_utc=AT, end_utc=AT + dt.timedelta(hours=25))
    with pytest.raises(ConfigError, match="CHK-ABSENCE-LENGTH"):
        ss._validate_absence(long)


def test_batch_reads_with_empty_employee_list(db):
    period = month_period(2029, 3)
    assert ss.SqlShiftAdapter(db, TZ).shifts_for([], period) == []
    assert ss.SqlAbsenceAdapter(db, TZ).absences_for([], period) == []


def test_drop_absence_unknown_is_noop(db):
    assert ss.SqlScheduleStore(db, TZ).drop_absence(BAD_ID) is None


def test_save_manual_rejects_inverted_shift(db):
    """Ручная запись с началом не раньше конца — ConfigError до сохранения."""
    from types import SimpleNamespace

    store = ss.SqlScheduleStore(db, TZ)
    bad = SimpleNamespace(start_utc=AT + dt.timedelta(hours=6), end_utc=AT)
    with pytest.raises(ConfigError, match="CHK-SHIFT-ORDER"):
        store.save_manual(str(BAD_ID), dt.date(2029, 3, 1), [bad])


def test_load_entries_without_employee_reads_all(db):
    store = ss.SqlScheduleStore(db, TZ)
    assert isinstance(store.load_entries(None, month_period(2029, 3)), list)
