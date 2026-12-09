"""Ветви истории гостя (stays/application/history.py): только незанимающие брони
(отмена) — истории ведения нет."""
from __future__ import annotations

import datetime as dt

from app.modules.guests.application.catalog import Guest
from app.modules.people.application import Employee
from app.modules.stays.adapters.orm import Occupant, Reservation
from app.modules.stays.application import history


def test_led_history_without_occupying_stays_is_empty(db):
    guest = Guest(last_name="Отменённый Гость", search_text="canceled")
    employee = Employee(full_name="Ведущий Историю")
    reservation = Reservation(number="LH1", check_in=dt.date(2029, 3, 1), check_out=dt.date(2029, 3, 3),
                              category_id=1, search_text="lh1", status="cancelled")
    db.add_all([guest, employee, reservation])
    db.flush()
    db.add(Occupant(reservation_id=reservation.id, guest_id=guest.id, date_from=reservation.check_in,
                    date_to=reservation.check_out, role="main"))
    db.flush()
    try:
        assert history.guest_led_history(db, guest.id, employee.id) == []
    finally:
        db.rollback()
