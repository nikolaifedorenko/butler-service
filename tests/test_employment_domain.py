"""Границы трудоустройства, кадровой истории и настроек графика."""
from datetime import date

import pytest

from app.core.errors import Validation

FIRST = date(2026, 1, 1)
LAST = date(2026, 1, 2)
NEXT = date(2026, 1, 3)


def test_visibility_uses_active_only_without_history():
    from app.modules.people.domain.employment import visible

    assert not visible(False, [], FIRST, LAST)
    assert visible(True, [], FIRST, LAST)
    assert visible(False, [(FIRST, LAST)], LAST, NEXT)
    assert not visible(True, [(FIRST, FIRST), (NEXT, None)], LAST, LAST)
    assert visible(True, [(FIRST, FIRST), (NEXT, None)], NEXT, NEXT)


def test_overlapping_blocks_and_rehire_boundary():
    from app.modules.employees.domain.lifecycle import BlockSpan, normalized_ends, resumes

    assert normalized_ends([BlockSpan(FIRST, None, "A"), BlockSpan(LAST, None, "B"),
                            BlockSpan(LAST, None, "A")]) == {0: None}
    assert resumes(FIRST, LAST, NEXT)
    assert not resumes(FIRST, FIRST, NEXT)


def test_base_cycle_validation():
    from app.modules.timesheet.application.base_schedule import validated_base
    from app.modules.timesheet.domain.base_schedule import working_flag

    cfg = validated_base("2/2", FIRST.isoformat(), {}, FIRST)
    assert working_flag(cfg, {}, LAST)
    assert not working_flag(cfg, {}, NEXT)
    with pytest.raises(ValueError, match="Блок «Тест»"):
        validated_base("?", FIRST.isoformat(), {"Тест": {}}, NEXT)


def test_unknown_rule_is_rejected_before_writing():
    from app.modules.settings.domain.rules import validate_keys

    validate_keys(["known"], {"known"})
    with pytest.raises(Validation, match="unknown"):
        validate_keys(["known", "unknown"], {"known"})


def test_calculation_uses_first_intersection_or_last_for_empty_window():
    from app.modules.people.domain.employment import calculation_interval

    history = [(FIRST, FIRST), (NEXT, None)]
    assert calculation_interval(history, FIRST, NEXT) == (FIRST, FIRST)
    assert calculation_interval(history, LAST, NEXT) == (NEXT, None)
    assert calculation_interval(history, LAST, LAST) == (NEXT, None)


def test_period_changes_and_clipping():
    from types import SimpleNamespace

    from app.modules.people.domain.employment import (
        PeriodData,
        closing,
        employed_on,
        legacy_period,
        opening,
        ranges_from_periods,
    )

    emp = SimpleNamespace(id=1, hired_at=FIRST, dismissed_at=LAST, active=False)
    old = legacy_period(emp)
    assert old.end_date == LAST
    assert employed_on([old], LAST)
    assert not employed_on([old], NEXT)
    assert opening(FIRST, FIRST) == "keep"
    assert opening(LAST, FIRST) == "extend"
    assert opening(FIRST, LAST) == "split"
    assert closing(FIRST, LAST, "old", "") == (LAST, "old")
    assert closing(LAST, FIRST, "", "") is None
    assert ranges_from_periods([old, PeriodData(1, NEXT, None, "")], NEXT, NEXT) == [
        {"start": "2026-01-03", "end": "2026-01-03", "open": True, "note": ""}
    ]


@pytest.mark.parametrize("department", [True, False])
def test_directory_names(department):
    from app.core.errors import Conflict
    from app.modules.employees.domain.lifecycle import directory_name, ensure_available

    assert directory_name("  Отель  ", department=department) == "Отель"
    with pytest.raises(Validation):
        directory_name(" ", department=department)
    ensure_available("Отель", False, department=department)
    with pytest.raises(Conflict):
        ensure_available("Отель", True, department=department)


def test_gap_in_block_history_and_default_pattern():
    from app.modules.employees.domain.lifecycle import (
        BlockChange,
        BlockSpan,
        individual_pattern,
        normalized_ends,
        parse_date,
    )

    assert normalized_ends([BlockSpan(FIRST, FIRST, "A"), BlockSpan(NEXT, None, "A")]) == {0: FIRST, 1: None}
    assert parse_date(None) is None
    assert individual_pattern(BlockChange("A"), "base") == {}


def test_schedule_defaults_and_override():
    from app.modules.timesheet.application.base_schedule import validated_base
    from app.modules.timesheet.domain.base_schedule import Assignment, effective_pattern

    with pytest.raises(ValueError, match="Опорная дата"):
        validated_base("2/2", "?", {}, NEXT)
    assert effective_pattern({}, Assignment("A", "week5", None))["off_weekdays"] == [5, 6]
    second = Assignment("Смена 2", "base", {"kind": "cycle", "value": "Я 8"})
    result = effective_pattern({"groups": {"Смена 2": {"value": "Я 9"}}}, second)
    assert result["invert"]
    assert result["value"] == "Я 8"


def test_board_excludes_dismissed_even_on_last_workday_but_history_remains():
    from app.modules.people.domain.employment import board_visible, visible

    history = [(FIRST, LAST)]
    assert visible(False, history, LAST, LAST)
    assert not board_visible(False, LAST, history, LAST)
    assert not board_visible(False, None, [], LAST)
    assert board_visible(True, None, [], LAST)
    assert board_visible(True, None, [*history, (NEXT, None)], NEXT)


def test_group_cycle_over_integer_limit_reports_group():
    """Число может пройти проверку формата и превысить предел преобразования int."""
    import sys

    from app.modules.timesheet.application.base_schedule import validated_base

    limit = sys.get_int_max_str_digits()
    if not limit:
        pytest.skip("В этом процессе отключён предел преобразования int")
    cycle = "9" * (limit + 1) + "/2"
    with pytest.raises(ValueError) as cause:
        int(cycle.split("/")[0])
    with pytest.raises(ValueError) as error:
        validated_base("2/2", FIRST.isoformat(), {"Бригада": {"cycle": cycle}}, NEXT)
    assert str(error.value) == f"Блок «Бригада»: {cause.value}"
