"""Ветви календаря периодов (timesheet/application/calendar_periods.py): несовместимая
гранулярность сохранённого периода — отказ, предыдущая половина для второй половины месяца."""
from __future__ import annotations

import pytest

from app.modules.timesheet.application.calendar_periods import previous_period, require_matching_granularity
from app.modules.timesheet.application.errors import PeriodConfigurationMismatchError
from app.modules.timesheet.application.months import half_month_period, month_period
from app.modules.timesheet.domain.settings.types import GRANULARITY_HALF_MONTH


def test_require_matching_granularity_rejects_mismatch():
    with pytest.raises(PeriodConfigurationMismatchError):
        require_matching_granularity(month_period(2029, 3), GRANULARITY_HALF_MONTH)


def test_previous_period_of_second_half_is_first_half():
    assert previous_period(half_month_period(2029, 3, 2), GRANULARITY_HALF_MONTH) == \
        half_month_period(2029, 3, 1)
    assert previous_period(half_month_period(2029, 3, 1), GRANULARITY_HALF_MONTH) == \
        half_month_period(2029, 2, 2)
