"""Ветви расписания задач (jobs/application/schedule.py): строка без известного
обработчика пропускается, расписание при этом продвигается."""
from __future__ import annotations

import datetime as dt

from app.core.time import local_now
from app.modules.jobs.adapters.orm import Schedule
from app.modules.jobs.adapters.schedule import SqlScheduleStore
from app.modules.jobs.application import schedule as sched


def test_tick_skips_unknown_schedule_name(db):
    row = Schedule(name="no_such_handler", every_seconds=60,
                   next_run_at=local_now() - dt.timedelta(seconds=5), last_run_at=None)
    db.add(row)
    db.flush()
    try:
        assert sched.tick(SqlScheduleStore(db), []) == 0
        assert row.last_run_at is not None and row.next_run_at > row.last_run_at
    finally:
        db.rollback()
