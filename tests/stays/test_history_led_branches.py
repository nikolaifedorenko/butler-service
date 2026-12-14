"""Ветви истории гостя (stays/application/history.py): только незанимающие брони
(отмена) — истории ведения нет."""
from __future__ import annotations

import datetime as dt

from app.modules.guests.application.catalog import Guest
from app.modules.people.application import Employee
from app.modules.stays.adapters.guest_history import SqlGuestHistory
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
        assert history.guest_led_history(SqlGuestHistory(db), guest.id, employee.id) == []
    finally:
        db.rollback()


def test_history_explicit_guest_replaces_group_only_for_selected_night(db):
    """В первую ночь действует вся группа, во вторую — персональное назначение."""
    from app.modules.stays.adapters.orm import CoverageGuest, CoverageLine, StayGroup

    first, second, end = (dt.date(2029, 3, i) for i in (1, 2, 3))
    guest = Guest(last_name="Гость группы", search_text="guest")
    own = Employee(full_name="Ведёт группу")
    other = Employee(full_name="Ведёт отдельно")
    group = StayGroup(title="Сопровождение")
    db.add_all([guest, own, other, group])
    db.flush()
    booking = Reservation(number="ГП", check_in=first, check_out=end, status="confirmed",
                          category_id=1, group_id=group.id)
    db.add(booking)
    db.flush()
    explicit = CoverageLine(day=second, employee_id=other.id, reservation_id=booking.id)
    db.add_all([
        Occupant(reservation_id=booking.id, guest_id=guest.id, date_from=first, date_to=end, role="main"),
        CoverageLine(day=first, employee_id=own.id, group_id=group.id),
        CoverageLine(day=second, employee_id=own.id, group_id=group.id),
        explicit,
    ])
    db.flush()
    db.add(CoverageGuest(coverage_id=explicit.id, guest_id=guest.id))
    db.flush()
    try:
        reader = SqlGuestHistory(db)
        stay, = history.guest_led_history(reader, guest.id, own.id)
        assert stay["led"] == [
            {"employee_id": own.id, "name": own.full_name, "me": True, "first": "2029-03-01", "last": "2029-03-02"},
            {"employee_id": other.id, "name": other.full_name, "me": False, "first": "2029-03-02", "last": "2029-03-03"},
        ]
        assert set(history.guest_stays(reader, guest.id)[0]["butlers"]) == {own.full_name, other.full_name}
    finally:
        db.rollback()


def test_employee_without_guests_has_no_history_or_logistics(db):
    from app.modules.stays.application import mine

    employee = Employee(full_name="Сотрудник без назначений")
    db.add(employee)
    db.flush()
    try:
        assert mine.owned_among(db, employee.id, set()) == set()
        assert mine.mine_guests(db, employee.id) == {"rows": [], "total": 0}
        summary = mine.mine_today(db, employee.id)
        assert summary["reservations"] == [] and summary["anniversaries"] == []
    finally:
        db.rollback()
