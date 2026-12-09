"""Ветви «кто ведёт сегодня» (stays/application/context.py): две строки покрытия одним
батлером на разных гостях брони — имя в ответе одно (дубликат отбрасывается)."""
from __future__ import annotations

import datetime as dt

from app.modules.fund.application.fund_versions import fund_for
from app.modules.guests.application.catalog import Guest
from app.modules.people.application import Employee
from app.modules.stays.adapters.orm import CoverageGuest, CoverageLine, Occupant, Reservation
from app.modules.stays.application import context
from app.modules.stays.domain.halfday import Piece


def test_butlers_on_dedupes_same_butler_across_guests(db):
    day = dt.date(2029, 5, 10)
    employee = Employee(full_name="Один Батлер", short_name="Один Б.")
    guest1 = Guest(last_name="ГостьОдин", search_text="g1")
    guest2 = Guest(last_name="ГостьДва", search_text="g2")
    reservation = Reservation(number="BO1", check_in=day, check_out=day + dt.timedelta(days=1),
                              category_id=1, search_text="bo1", status="confirmed")
    db.add_all([employee, guest1, guest2, reservation])
    db.flush()
    occupants = [
        Occupant(reservation_id=reservation.id, guest_id=guest1.id,
                 date_from=reservation.check_in, date_to=reservation.check_out, role="main"),
        Occupant(reservation_id=reservation.id, guest_id=guest2.id,
                 date_from=reservation.check_in, date_to=reservation.check_out, role="main"),
    ]
    db.add_all(occupants)
    db.flush()
    for guest in (guest1, guest2):
        line = CoverageLine(day=day, employee_id=employee.id, reservation_id=reservation.id, source="test")
        db.add(line)
        db.flush()
        db.add(CoverageGuest(coverage_id=line.id, guest_id=guest.id))
    db.flush()
    piece = Piece(0, 0, 1, day, day, 2 * day.toordinal() + 1, 2 * day.toordinal() + 1)
    try:
        out = context.butlers_on(db, day, [reservation], {reservation.id: [piece]},
                                 {(reservation.id, 0): 5},
                                 {reservation.id: occupants},
                                 {guest1.id: guest1, guest2.id: guest2}, fund_for(db, day, day))
        assert out[reservation.id] == ["Один Б."]
    finally:
        db.rollback()
