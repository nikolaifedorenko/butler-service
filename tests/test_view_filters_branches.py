"""Ветви фильтров фонда (stays/application/view_filters.py): бронь без объекта
не проходит фильтры по узлу, флагам и этажу."""
from __future__ import annotations

from types import SimpleNamespace

from app.modules.stays.application.view_filters import fund_match


def test_fund_match_without_unit_rejects_group_filter():
    snap = SimpleNamespace(units={}, categories={})
    filters = SimpleNamespace(group_ids=(1,), category_ids=(), flag_ids=(), floor=None)
    assert fund_match(snap, None, 5, filters) is False
