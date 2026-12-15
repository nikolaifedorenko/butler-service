"""История правок словаря смен (shiftrev): заморозка прежних значений, ревизии, архивация."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from app.modules.timesheet.adapters.orm import ShiftRevision, ShiftType
from app.modules.timesheet.adapters.sql_shift_dictionary import SqlShiftDictionary
from app.modules.timesheet.application import shiftrev


def _shift(db, **kw) -> ShiftType:
    st = ShiftType(code="T" + uuid.uuid4().hex[:8].upper(), name="Тестовая 08:00–20:00",
                   start_time="08:00", end_time="20:00", **kw)
    db.add(st)
    db.flush()
    return st


def _revisions(db, shift_id: int) -> list[ShiftRevision]:
    return list(db.scalars(select(ShiftRevision).where(ShiftRevision.shift_type_id == shift_id)
                           .order_by(ShiftRevision.valid_from)))


def test_freeze_creates_epoch_revision_once(db):
    st = _shift(db)
    shiftrev.freeze_before_update(SqlShiftDictionary(db), st, dt.date(2026, 12, 5))
    shiftrev.freeze_before_update(SqlShiftDictionary(db), st, dt.date(2026, 12, 6))     # повтор — без дубля
    revs = _revisions(db, st.id)
    assert len(revs) == 1
    assert revs[0].valid_from == shiftrev.EPOCH
    assert revs[0].start_time == "08:00" and revs[0].code == st.code


def test_add_revision_records_new_values_from_date(db):
    st = _shift(db)
    st.start_time = "10:00"
    rev = shiftrev.add_revision(SqlShiftDictionary(db), st, dt.date(2026, 12, 5))
    assert rev.valid_from == dt.date(2026, 12, 5) and rev.start_time == "10:00"
    assert [r.valid_from for r in _revisions(db, st.id)] == [dt.date(2026, 12, 5)]


def test_archive_shift_freezes_history_and_deactivates(db):
    st = _shift(db)
    shiftrev.archive_shift(SqlShiftDictionary(db), st)
    assert st.active is False and st.archived_at is not None
    revs = _revisions(db, st.id)
    assert len(revs) == 1 and revs[0].valid_from == shiftrev.EPOCH
    assert revs[0].name == "Тестовая 08:00–20:00"                   # прежние значения сохранены
