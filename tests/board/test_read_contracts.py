"""Nested response contracts for the units board and the reservation card."""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.modules.board.interface.schemas import ReservationCardOut, UnitsBoardOut


@pytest.fixture
def occupancy_board():
    return {
        "visibility": "occupancy", "days": ["2029-02-01"], "units": [], "holds": [], "blocks": [], "warnings": [],
        "bars": [{
            "reservation_id": 7, "seg_index": 0, "unit_id": None, "category_id": 2, "status": "confirmed",
            "start": "2029-02-01", "end": "2029-02-03", "start_pos": 1481501, "end_pos": 1481504,
            "early": False, "late": False, "guests_count": 2, "overbooked": False,
        }],
    }


def test_board_contract_retains_absent_keys_without_removing_explicit_null(occupancy_board):
    contract = TypeAdapter(UnitsBoardOut)
    serialized = contract.dump_python(contract.validate_python(occupancy_board), mode="json", exclude_unset=True)
    assert serialized == occupancy_board


@pytest.mark.parametrize(("field", "value", "error"), [
    ("start_pos", "1481501", "int_type"),
    ("main_guest", "Иванов И.", "extra_forbidden"),
    ("end", "03-02-2029", "date_from_datetime_parsing"),
])
def test_board_contract_rejects_wrong_types_or_exposure(occupancy_board, field, value, error):
    occupancy_board["bars"][0][field] = value
    with pytest.raises(ValidationError) as failure:
        TypeAdapter(UnitsBoardOut).validate_python(occupancy_board)
    errors = failure.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"][-1] == field and errors[0]["type"] == error


def test_reservation_card_contract_rejects_missing_segment_boundary(names_client, demo_small):
    rid = demo_small.res[3]["id"]
    response = names_client.get(f"/api/stays/reservations/{rid}/card")
    assert response.status_code == 200
    payload = response.json()
    del payload["segments"][0]["end"]
    with pytest.raises(ValidationError) as failure:
        ReservationCardOut.model_validate(payload)
    assert [(e["loc"], e["type"]) for e in failure.value.errors()] == [(('segments', 0, 'end'), 'missing')]
