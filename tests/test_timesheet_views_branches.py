"""Ветви видов Табеля (timesheet/application/views.py): дни вне трудоустройства —
«не в штате»."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from app.modules.timesheet.application import views
from app.modules.timesheet.domain.types.entities import Employment, Period


def test_out_of_staff_days_marks_days_outside_employment():
    view = SimpleNamespace(employment=Employment(dt.date(2029, 3, 5), dt.date(2029, 3, 8)))
    requested = Period(dt.date(2029, 3, 1), dt.date(2029, 3, 10))
    assert views._out_of_staff_days(view, requested) == \
        ["2029-03-01", "2029-03-02", "2029-03-03", "2029-03-04", "2029-03-09", "2029-03-10"]
