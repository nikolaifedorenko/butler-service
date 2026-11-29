"""Право записи зависит от брони, сессии и токена."""
import datetime as dt

import pytest

from app.modules.stays.domain.edit_lease import EditLease, LeaseDenied, lease_deadline, require_write_access

INSTANT = dt.datetime(2026, 11, 29, 9, 0, tzinfo=dt.UTC)
OWNER = EditLease(reservation_id=15, session_id=30, token="owner", editor="Анна")
NEIGHBOR = EditLease(reservation_id=16, session_id=40, token="neighbor", editor="Иван")


def test_lease_deadline_is_two_minutes_after_the_given_instant():
    assert lease_deadline(INSTANT) == dt.datetime(2026, 11, 29, 9, 2, tzinfo=dt.UTC)


def test_unleased_reservation_can_be_changed_without_a_token():
    assert require_write_access([], 30) is None


def test_owner_can_save_with_current_token():
    assert require_write_access([OWNER], 30, editing_id=15, token="owner") is OWNER


@pytest.mark.parametrize(("leases", "session_id", "editing_id", "token", "editor"), [
    ([OWNER], 30, None, None, "Анна"),
    ([OWNER], 40, 15, "owner", "Анна"),
    ([OWNER], 30, 15, "old", "Анна"),
    ([OWNER], 30, 16, "owner", "Анна"),
    ([OWNER, NEIGHBOR], 30, 15, "owner", "Иван"),
    ([], 30, 15, "owner", None),
])
def test_write_reports_the_blocking_editor_or_expired_token(leases, session_id, editing_id, token, editor):
    with pytest.raises(LeaseDenied) as result:
        require_write_access(leases, session_id, editing_id=editing_id, token=token)
    assert result.value.editor == editor
