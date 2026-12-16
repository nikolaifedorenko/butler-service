"""Правила смены без сессии БД и системных часов."""
import datetime as dt

import pytest

from app.core.errors import ConfirmationRequired, Conflict
from app.modules.night.domain import shift

ZONE = dt.timezone(dt.timedelta(hours=3))
NOW = dt.datetime(2026, 1, 1, 8, tzinfo=ZONE)


def test_deadline_crosses_year_and_includes_eight() -> None:
    day = dt.date(2025, 12, 31)
    assert shift.close_deadline(day, ZONE) == NOW
    assert shift.due(day, NOW)
    assert not shift.due(day, NOW - dt.timedelta(microseconds=1))


def test_locked_report_must_still_be_open_and_never_reopened() -> None:
    assert shift.auto_closable("open", None)
    assert not shift.auto_closable("closed", None)
    assert not shift.auto_closable("open", NOW)


@pytest.mark.parametrize(("areas", "cars", "count"), [
    (["done"], False, 0), (["free", "taken", "done"], True, 2), (["free"], False, 1),
])
def test_manual_partial_requires_confirmation(areas: list[str], cars: bool, count: int) -> None:
    with pytest.raises(ConfirmationRequired) as error:
        shift.close("open", areas, cars, NOW, reason="manual", force=False)
    assert error.value.data == {"unanswered": count}
    assert ("электрокаров" in str(error.value)) == (not cars)
    assert ("областей" in str(error.value)) == bool(count)
    assert shift.close("open", areas, cars, NOW, reason="manual", force=True).result == "partial"
    assert shift.close("open", areas, cars, NOW, reason="auto", force=False).result == "partial"


def test_reopen_clears_outcome_and_preserves_time_on_manual_close() -> None:
    opened = shift.reopen("closed", NOW)
    assert opened == shift.Outcome("open", "", None, "", NOW)
    later = NOW + dt.timedelta(minutes=5)
    assert shift.close("open", ["done"], True, later, reason="manual", force=False,
                       reopened_at=opened.reopened_at) == shift.Outcome("closed", "full", later, "manual", NOW)
    assert shift.close("open", [], True, NOW, reason="auto", force=False) == shift.Outcome("closed", "full", NOW, "auto", None)


def test_repeat_transitions_rejected_even_when_forced() -> None:
    with pytest.raises(Conflict):
        shift.reopen("open", NOW)
    with pytest.raises(Conflict):
        shift.close("closed", [], False, NOW, reason="manual", force=True)
