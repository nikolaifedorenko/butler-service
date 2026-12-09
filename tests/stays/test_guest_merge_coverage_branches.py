"""Ветви слияния гостей (stays/application/guest_merge.py): общая строка покрытия
обоих гостей — связь сливаемого удаляется до переноса."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from app.modules.guests.application.catalog import Guest
from app.modules.people.application import Employee
from app.modules.stays.adapters.orm import CoverageGuest, CoverageLine, Reservation
from app.modules.stays.application import guest_merge


def test_merge_coverage_drops_duplicate_guest_link(db):
    employee = Employee(full_name="Слияние Покрытие")
    keep = Guest(last_name="Кип", search_text="keep")
    drop = Guest(last_name="Дроп", search_text="drop")
    reservation = Reservation(number="MC1", check_in=dt.date(2029, 3, 1), check_out=dt.date(2029, 3, 3),
                              category_id=1, search_text="mc1")
    db.add_all([employee, keep, drop, reservation])
    db.flush()
    line = CoverageLine(day=dt.date(2029, 3, 1), employee_id=employee.id,
                        reservation_id=reservation.id, source="test")
    db.add(line)
    db.flush()
    db.add_all([CoverageGuest(coverage_id=line.id, guest_id=keep.id),
                CoverageGuest(coverage_id=line.id, guest_id=drop.id)])
    db.flush()
    try:
        guest_merge.merge_coverage(db, keep.id, drop.id)
        links = db.scalars(select(CoverageGuest.guest_id).where(CoverageGuest.coverage_id == line.id)).all()
        assert sorted(links) == [keep.id]
    finally:
        db.rollback()
