"""Проверки не пропускают некорректные внутренние результаты расчёта Табеля."""

from dataclasses import replace

import pytest

from app.modules.timesheet.domain.checks.check_cards import check_cards, check_pef_coverage
from app.modules.timesheet.domain.checks.check_cascade import check_cascade
from app.modules.timesheet.domain.checks.check_deferred import check_deferred
from app.modules.timesheet.domain.checks.check_placement import check_placement
from app.modules.timesheet.domain.checks.check_raw_intervals import check_raw_intervals
from app.modules.timesheet.domain.checks.check_result import Totals, check_result
from app.modules.timesheet.domain.checks.check_segments import check_segments
from app.modules.timesheet.domain.checks.check_sessions import check_sessions
from app.modules.timesheet.domain.codes_registry import invariant_codes as inv
from app.modules.timesheet.domain.placement.codes import Codes
from app.modules.timesheet.domain.types.entities import DeferredBlock, Interval, RawInterval
from app.modules.timesheet.domain.types.errors import InvariantViolationError
from app.modules.timesheet.domain.types.results import Cut

from .helpers import at, d, day, period, run_settle, settings

DAY = d(1)
PERIOD = period(DAY, DAY)


@pytest.fixture
def empty_result():
    return run_settle(PERIOD, [day(1, "ОТ")], [], mode="view")


@pytest.mark.parametrize(("changes", "code", "details"), [
    ({"debt_minutes": -60}, inv.INV_DEBT_NON_NEGATIVE, {"day": DAY, "debt": -60}),
    ({"work_minutes": 60}, inv.INV_WORK_LE_FACT, {"day": DAY}),
    ({"work_minutes": 60, "full_fact_minutes": 60}, inv.INV_WORK_LE_WINDOW, {"day": DAY, "work": 60, "window": 0}),
    ({"codes": {"ДЯ": 60}}, inv.INV_CODES_EQ_OVERTIME, {"day": DAY}),
    ({"full_fact_minutes": 60}, inv.INV_FACT_SPLIT, {"day": DAY}),
    ({"plan_minutes": 1}, inv.INV_GRID, {"day": DAY, "card": {"plan": 1}}),
    ({"plan_equals_fact_applied": True, "plan_minutes": 60}, inv.INV_PLAN_EQUALS_FACT_ZERO, {"day": DAY}),
])
def test_bad_card_is_rejected_with_day_and_reason(empty_result, changes, code, details):
    card = replace(empty_result.cards[0], **changes)
    with pytest.raises(InvariantViolationError) as failure:
        check_cards([card], {DAY: day(1, "ОТ")}, settings())
    assert (failure.value.code, failure.value.data) == (code, details)


@pytest.mark.parametrize(("rows", "applied", "missing"), [
    ([day(1, "ОТ")], {}, (DAY,)),
    ([], {DAY: False}, ()),
])
def test_plan_equals_fact_requires_both_rows_and_markers(rows, applied, missing):
    with pytest.raises(InvariantViolationError) as failure:
        check_pef_coverage(PERIOD, rows, applied)
    assert failure.value.code == inv.INV_CARDS_COVER_PERIOD
    assert failure.value.data == {"missing_pef_days": missing, "days_rows": len(rows), "period_days": 1}


@pytest.mark.parametrize(("mode", "changes", "created", "code"), [
    ("view", {"total_debt_minutes": 60}, 0, inv.INV_TOTAL_DEBT),
    ("close", {"bank_closed_minutes": 60}, 0, inv.INV_BANK_CLOSED),
    ("close", {"paid_with_bank_minutes": 60, "bank_closed_minutes": -60}, 0, inv.INV_CLOSE_BALANCE),
    ("view", {"bank_closed_minutes": 60}, 0, inv.INV_VIEW_MODE),
    ("view", {}, 60, inv.INV_MINUTES_CONSERVED),
    ("view", {"cards": ()}, 0, inv.INV_CARDS_COVER_PERIOD),
])
def test_bad_period_totals_are_rejected_before_the_result_can_be_saved(empty_result, mode, changes, created, code):
    with pytest.raises(InvariantViolationError) as failure:
        check_result(replace(empty_result, **changes), Totals(created, 0), mode, PERIOD)
    assert failure.value.code == code


@pytest.mark.parametrize(("need", "taken", "paid", "code"), [
    (60, 0, 0, inv.INV_CLOSE_BALANCE),
    (0, 0, 0, inv.INV_CUT_POSITIVE),
])
def test_cascade_rejects_unbalanced_or_empty_cut(need, taken, paid, code):
    with pytest.raises(InvariantViolationError) as failure:
        check_cascade(need, [Cut(DAY, DAY, "ДЯ", taken, paid)], 0, settings())
    assert failure.value.code == code


@pytest.mark.parametrize("minutes", [0, 61])
def test_deferred_minutes_must_be_positive_and_on_the_grid(minutes):
    with pytest.raises(InvariantViolationError) as failure:
        check_deferred([DeferredBlock(DAY, "ДЯ", minutes)], 60)
    assert failure.value.code == inv.INV_DEFERRED_POSITIVE
    assert failure.value.data == {"source_day": DAY, "tariff": "ДЯ", "minutes": minutes}


@pytest.mark.parametrize(("intervals", "code", "details"), [
    ([Interval(DAY, -60, 60)], inv.INV_INTERVAL_WITHIN_DAY, {"day": DAY, "start": -60, "end": 60}),
    ([Interval(DAY, 1, 60)], inv.INV_GRID, {"day": DAY, "start": 1, "end": 60}),
    ([Interval(DAY, 0, 960), Interval(DAY, 480, 1440)], inv.INV_INTERVAL_WITHIN_DAY, {"day": DAY, "fact": 1920}),
])
def test_calculation_intervals_are_bounded_and_on_the_grid(intervals, code, details):
    with pytest.raises(InvariantViolationError) as failure:
        check_sessions({DAY: intervals}, 60)
    assert (failure.value.code, failure.value.data) == (code, details)


@pytest.mark.parametrize(("check", "item", "code"), [
    (check_raw_intervals, RawInterval(DAY, at(1, 23), at(2, 1)), inv.INV_INTERVAL_WITHIN_DAY),
    (check_segments, (at(1, 23), at(2, 1)), inv.INV_SEGMENT_WITHIN_DAY),
])
def test_presence_and_schedule_intervals_cannot_cross_the_local_day(check, item, code):
    with pytest.raises(InvariantViolationError) as failure:
        check({DAY: [item]}, settings())
    assert (failure.value.code, failure.value.data) == (
        code, {"day": DAY, "start": at(1, 23).isoformat(), "end": at(2, 1).isoformat()},
    )


def test_placement_rejects_day_limit_excluded_day_and_backward_transfer(empty_result):
    config = settings()
    card = empty_result.cards[0]
    rows = {DAY: day(1, "ОТ")}
    codes = Codes()
    codes.add(DAY, "ДЯ", 60, DAY)
    with pytest.raises(InvariantViolationError) as failure:
        check_placement([replace(card, plan_minutes=config.day_limit_minutes)], rows, codes, config)
    assert failure.value.code == inv.INV_DAY_LIMIT
    with pytest.raises(InvariantViolationError) as failure:
        check_placement([card], rows, codes, config)
    assert failure.value.code == inv.INV_NO_CODES_WHEN_EXCLUDED
    codes = Codes()
    codes.add(d(2), "ДЯ", 60, DAY)
    with pytest.raises(InvariantViolationError) as failure:
        check_placement([], rows, codes, config)
    assert failure.value.code == inv.INV_PLACEMENT_FORWARD
