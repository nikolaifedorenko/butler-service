"""Переходы статусов и правила позднего заезда."""
import datetime as dt

import pytest

from app.modules.stays.domain.reservation_status import (
    ArrivalRoster,
    StatusRuleError,
    check_transition,
    late_arrival_date,
    plan_arrival_roster,
)


def day(value: int) -> dt.date:
    return dt.date(2042, 5, value)


@pytest.mark.parametrize(("current", "target"), [
    ("tentative", "confirmed"), ("tentative", "cancelled"), ("tentative", "no_show"),
    ("confirmed", "tentative"), ("confirmed", "in_house"), ("confirmed", "cancelled"), ("confirmed", "no_show"),
    ("in_house", "checked_out"), ("in_house", "confirmed"),
    ("checked_out", "in_house"), ("cancelled", "confirmed"),
])
def test_allowed_transition_does_not_move_arrival(current, target):
    assert check_transition(current, target, check_in=day(5), today=day(5)) is False


def test_no_show_reactivation_requires_review_of_the_arrival():
    assert check_transition("no_show", "confirmed", check_in=day(5), today=day(6)) is True


@pytest.mark.parametrize(("target", "today", "message"), [
    ("unknown", day(5), "Неизвестный статус"),
    ("checked_out", day(5), "Нельзя перевести бронь из «подтверждена» в «выехал»"),
    ("no_show", day(4), "Отметить «не заехал» можно с даты заезда"),
])
def test_disallowed_transitions_report_the_current_api_message(target, today, message):
    with pytest.raises(StatusRuleError, match=message):
        check_transition("confirmed", target, check_in=day(5), today=today)


@pytest.mark.parametrize(("requested", "message"), [
    (None, "Укажите новую дату заезда"),
    (day(4), "Новая дата заезда — не раньше прежней"),
])
def test_late_arrival_requires_date_on_or_after_original(requested, message):
    with pytest.raises(StatusRuleError, match=message):
        late_arrival_date(day(5), requested)


def test_late_arrival_can_keep_the_original_date():
    assert late_arrival_date(day(5), day(5)) == day(5)


def test_roster_plan_drops_departed_guests_and_retains_ids_of_remaining_rows():
    roster = {
        31: {"date_from": day(5), "date_to": day(7), "role": "guest"},
        32: {"date_from": day(5), "date_to": day(10), "role": "main"},
        33: {"date_from": day(9), "date_to": day(10), "role": "guest"},
    }
    assert plan_arrival_roster(day(7), day(10), roster) == ArrivalRoster(
        check_in=day(7), remove_ids=(31,), move_ids=(32,),
    )
    assert roster[32]["date_from"] == day(5)


def test_empty_roster_from_external_sources_remains_valid():
    assert plan_arrival_roster(day(7), day(10), {}) == ArrivalRoster(
        check_in=day(7), remove_ids=(), move_ids=(),
    )


def test_plan_rejects_gap_after_new_arrival():
    with pytest.raises(StatusRuleError, match="На 07.05 нет главного гостя"):
        plan_arrival_roster(day(7), day(10), {
            31: {"date_from": day(5), "date_to": day(7), "role": "main"},
            32: {"date_from": day(8), "date_to": day(10), "role": "main"},
        })
