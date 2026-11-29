"""Пограничные контракты настроек, справочников и интервалов Табеля."""


import pytest

from app.modules.timesheet.domain.day_card.category_of import category_of
from app.modules.timesheet.domain.day_card.fmt_hours import fmt_hours
from app.modules.timesheet.domain.day_card.policy_of import policy_of
from app.modules.timesheet.domain.schedule.shift_segments import shift_segments
from app.modules.timesheet.domain.settings.checks.defaults import check_defaults
from app.modules.timesheet.domain.settings.checks.grid import check_grid
from app.modules.timesheet.domain.settings.checks.modifier_conflict import check_modifier_conflict
from app.modules.timesheet.domain.settings.checks.modifier_type import check_modifier_type
from app.modules.timesheet.domain.settings.checks.window_key import check_window_key
from app.modules.timesheet.domain.settings.resolve_modifier import resolve_modifier_trace
from app.modules.timesheet.domain.settings.types import MOD_DOUBLE, GlobalDefaults, ModifierEntry, Window
from app.modules.timesheet.domain.types.errors import ConfigError, UnknownDayCodeError
from app.modules.timesheet.domain.types.results import Reason

from .helpers import at, d, day, double, period, settings, shift


def test_default_setting_types_are_checked_without_coercion():
    config = settings(global_defaults=GlobalDefaults("false", 1, "иногда"))
    assert check_defaults(config) == [
        ("CHK-DEFAULTS", {"modifier": "double_overtime", "value": "false"}),
        ("CHK-DEFAULTS", {"modifier": "pays_overtime", "value": 1}),
        ("CHK-DEFAULTS", {"modifier": "plan_equals_fact", "value": "иногда"}),
    ]


def test_invalid_step_does_not_mask_validation_with_division_by_zero():
    assert check_grid(settings(step_minutes=0)) == []


def test_window_key_requires_whole_minutes_and_a_day_code_with_hours():
    config = settings(windows={"Я 10,01": Window(0, 600), "В 8": Window(0, 480)})
    assert check_window_key(config) == [
        ("CHK-WINDOW-KEY", {"value": "Я 10,01", "reason": "non_canonical_format"}),
        ("CHK-WINDOW-KEY", {"value": "В 8", "reason": "code_carries_no_hours"}),
    ]


def test_timesheet_hours_use_only_exact_decimal_values():
    assert [fmt_hours(minutes) for minutes in (15, 30, 60)] == ["0,25", "0,5", "1"]
    with pytest.raises(ValueError, match="minutes not representable"):
        fmt_hours(1)


def test_unknown_modifier_has_an_explicit_type_error():
    config = settings(modifiers=[ModifierEntry("unknown", True, day=d(1))])
    assert check_modifier_type(config) == [("CHK-MODIFIER-TYPE", {"name": "unknown", "value": True})]


def test_modifier_conflict_reports_first_shared_day_for_equal_scopes():
    group = "Смена 1"
    config = settings(modifiers=[
        double(group=group, period_=period(d(1), d(5))),
        double(group=group, period_=period(d(5), d(9))),
        double(group=group, period_=period(d(10), d(15))),
        double(group="Смена 2", period_=period(d(5), d(9))),
        double(n=5, group=group),
        double(n=5, group=group),
    ])
    conflicts = check_modifier_conflict(config)
    assert [(code, details["level"], details["entries"], details["day"]) for code, details in conflicts] == [
        ("CHK-MODIFIER-CONFLICT", 4, (0, 1), d(5)),
        ("CHK-MODIFIER-CONFLICT", 3, (4, 5), d(5)),
    ]


def test_missing_modifier_default_is_reported_with_its_name():
    with pytest.raises(ConfigError) as failure:
        resolve_modifier_trace(MOD_DOUBLE, day(1, "В"), settings(global_defaults=GlobalDefaults()))
    assert failure.value.violations == (("CHK-DEFAULTS", {"modifier": MOD_DOUBLE}),)


def test_uncovered_minute_and_unknown_day_code_identify_the_bad_value():
    with pytest.raises(ConfigError) as failure:
        category_of(45, settings(categories=()))
    assert failure.value.violations == (("CHK-CATEGORIES-COVER", {"minute": 45}),)
    with pytest.raises(UnknownDayCodeError) as invalid_day:
        policy_of(day(1, "НЕТ_КОДА"), settings())
    assert (invalid_day.value.code, invalid_day.value.day) == ("НЕТ_КОДА", d(1))


def test_empty_shift_does_not_create_a_presence_segment():
    moment = at(1, 8)
    assert shift_segments([shift(moment, moment)], settings()) == {}


def test_reason_copies_nested_data_and_rejects_non_data_values():
    source = {"items": [{"minutes": 30}]}
    reason = Reason("step", "code", source)
    source["items"][0]["minutes"] = 90
    assert reason.data["items"] == ({"minutes": 30},)
    with pytest.raises(TypeError, match="invalid DataValue type: object"):
        Reason("step", "code", {"value": object()})
