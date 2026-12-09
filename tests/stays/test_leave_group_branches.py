"""Ветви выхода из группы (stays/application/reservation_edit.py): бронь вне группы
совместного проживания — отказ."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.identity import User
from app.modules.stays.adapters.orm import Reservation
from app.modules.stays.application import reservations
from app.modules.stays.application.reservation_edit import LeaveIn, leave_group


def test_leave_group_requires_cohabitation(db, monkeypatch):
    from types import SimpleNamespace

    reservation = Reservation(number="LG1", check_in=dt.date(2029, 3, 1), check_out=dt.date(2029, 3, 3),
                              category_id=1, search_text="lg1")
    db.add(reservation)
    db.flush()
    monkeypatch.setattr("app.modules.stays.application.reservation_edit.lock_module", lambda db: None)
    monkeypatch.setattr("app.modules.stays.application.reservation_edit.edit_lease.guard", lambda *a, **k: None)
    groups = SimpleNamespace(bookings=lambda rids: {reservation.id: reservation})
    user = db.scalar(select(User).where(User.username == "admin"))
    try:
        with pytest.raises(reservations.ReservationInvalid, match="не в группе"):
            leave_group(db, Principal(user, None), LeaveIn(reservation_id=reservation.id),
                        leases=SimpleNamespace(), groups=groups, preview_only=False)
    finally:
        db.rollback()
