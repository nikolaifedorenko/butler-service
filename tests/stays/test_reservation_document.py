"""Контракт документа сохранения независимо от HTTP и PostgreSQL."""
import datetime as dt

from app.modules.stays.application.reservation_forms import ReservationIn
from app.modules.stays.domain.reservation_document import (
    GroupSchedule,
    ReservationDocument,
    StayOccupancy,
    normalize_schedule,
    occupancy_error,
    valid_group_moves,
)


def day(value: int) -> dt.date:
    return dt.date(2029, 2, value)


def booking(**fields) -> ReservationDocument:
    return {
        "check_in": day(1), "check_out": day(6), "category_id": 10,
        "moves": [], "occupants": [], "companions": [], "logistics": [],
        **fields,
    }


def test_group_adoption_preserves_default_payment_and_original_document():
    draft = booking(paid_category_id=10, moves=[{"move_date": day(3), "category_id": 30}])
    schedule = GroupSchedule(20, [(day(4), 40)])
    assert normalize_schedule(draft, schedule) == booking(
        category_id=20, paid_category_id=None, moves=[{"move_date": day(4), "category_id": 40}],
    )
    assert draft["category_id"] == 10
    assert draft["moves"] == [{"move_date": day(3), "category_id": 30}]
    assert draft["paid_category_id"] == 10


def test_group_category_can_also_make_an_explicit_payment_the_default():
    result = normalize_schedule(booking(paid_category_id=20), GroupSchedule(20, []))
    assert result["paid_category_id"] is None


def test_payment_for_another_category_remains_explicit():
    assert normalize_schedule(booking(paid_category_id=30), None)["paid_category_id"] == 30
    assert normalize_schedule(booking(paid_category_id=10), None)["paid_category_id"] is None
    assert "paid_category_id" not in normalize_schedule(booking(), None)


def test_group_moves_fit_strictly_between_each_members_dates():
    assert valid_group_moves(day(1), day(5), [])
    assert valid_group_moves(day(1), day(5), [{"move_date": day(4), "category_id": 10}])
    assert not valid_group_moves(day(1), day(5), [{"move_date": day(1), "category_id": 10}])
    assert not valid_group_moves(day(1), day(5), [{"move_date": day(5), "category_id": 10}])


def occupant(start: int, end: int, role: str = "main") -> StayOccupancy:
    return {"date_from": day(start), "date_to": day(end), "role": role}


def test_empty_occupancy_and_main_guest_change_are_allowed():
    assert occupancy_error(day(1), day(6), []) is None
    assert occupancy_error(day(1), day(6), [occupant(1, 3), occupant(3, 6), occupant(2, 5, "guest")]) is None


def test_occupancy_errors_identify_the_first_invalid_night_or_input():
    assert occupancy_error(day(1), day(6), [occupant(1, 3)]) == "На 03.02 нет главного гостя"
    assert occupancy_error(day(1), day(6), [occupant(1, 6), occupant(2, 4)]) == "На 02.02 два главных гостя"
    assert occupancy_error(day(1), day(6), [occupant(1, 7)]) == "Даты гостя вне дат брони"
    assert occupancy_error(day(1), day(6), [occupant(1, 6, "unknown")]) == "Роль гостя: главный или проживающий"


def test_form_document_keeps_dates_children_and_pins_but_omits_editor_state():
    form = ReservationIn.model_validate({
        "check_in": "2029-02-01", "check_out": "2029-02-06", "category_id": 10,
        "moves": [{"move_date": "2029-02-03", "category_id": 20}],
        "occupants": [{"id": 33, "guest_id": 7, "date_from": "2029-02-01",
                       "date_to": "2029-02-06", "role": "main"}],
        "companions": [{"kind": "pet", "description": "Кошка"}],
        "logistics": [{"kind": "transfer", "date": "2029-02-01", "time": "12:30"}],
        "pins": {"0": None, "1": 58}, "fields": {"comment": "Поезд"},
        "version": 3, "edit_token": "a" * 32,
    })
    assert form.to_document() == form.model_dump(exclude={"version", "edit_token"})
