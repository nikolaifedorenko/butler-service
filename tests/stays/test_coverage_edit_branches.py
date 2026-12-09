"""Ветви правки покрытия (stays/application/coverage_edit.py): окно длиннее лимита — отказ."""
from __future__ import annotations

import datetime as dt

import pytest

from app.core.errors import Validation
from app.modules.stays.application import coverage_edit


def test_coverage_span_rejects_too_long_window():
    first = dt.date(2029, 3, 1)
    with pytest.raises(Validation, match="не больше"):
        coverage_edit._span(first, first + dt.timedelta(days=70))
