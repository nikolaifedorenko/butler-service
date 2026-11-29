"""Rules for editing a guest profile without a database or HTTP."""

import datetime as dt

import pytest

from app.modules.guests.application.guest_forms import GuestIn, GuestUpdateIn
from app.modules.guests.domain.profile import InvalidPhone, normalize_phone
from app.modules.stays.application.guest_profile_policy import (
    GuestRevisionConflict,
    require_current_revision,
    should_update_reservations,
)


@pytest.mark.parametrize(("raw", "expected"), [
    (" ", ""),
    ("8 (916) 123-45-67", "+79161234567"),
    ("9161234567", "+79161234567"),
    ("+44 20 7946 0958", "+442079460958"),
    ("00442079460958", "+442079460958"),
])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_invalid_phone():
    with pytest.raises(InvalidPhone, match="Телефон"):
        normalize_phone("123")


def test_legacy_and_matching_profile_revisions_are_current():
    require_current_revision(None, "current")
    require_current_revision("current", "current")


def test_stale_revision_is_a_typed_conflict():
    with pytest.raises(GuestRevisionConflict) as error:
        require_current_revision("stale", "current")
    assert error.value.detail == {"message": error.value.message, "guest_revision": True}


@pytest.mark.parametrize(("patch", "requested", "result"), [
    ({"vip_code_id": None}, False, False),
    ({}, True, False),
    ({"vip_code_id": 4}, True, False),
    ({"vip_code_id": None}, True, True),
])
def test_vip_update_is_only_propagated_when_requested_and_changed(patch, requested, result):
    assert should_update_reservations(patch, 4, requested=requested) is result


def test_patch_types_and_omission_match_storage():
    assert GuestUpdateIn().patch() == {}
    profile = GuestUpdateIn.model_validate({
        "birth_date": "1980-04-03", "special_dates": [{"date": "2026-01-01", "what": "Событие"}],
        "fields": {"available": True}, "update_reservations": False,
    })
    assert profile.patch() == {
        "birth_date": dt.date(1980, 4, 3),
        "special_dates": [{"date": "2026-01-01", "what": "Событие"}],
        "fields": {"available": True},
    }


def test_existing_create_body_can_still_send_extra_special_date_properties():
    profile = GuestIn.model_validate({
        "last_name": "Иванов", "special_dates": [{"date": "2026-01-01", "what": "Событие", "display": True}],
    })
    assert profile.model_dump(mode="json")["special_dates"] == [{"date": "2026-01-01", "what": "Событие"}]
