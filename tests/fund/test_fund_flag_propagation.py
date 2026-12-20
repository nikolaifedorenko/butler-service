"""Одиночный выбор переносится целиком, остальные особенности — независимо."""
import datetime as dt
from types import SimpleNamespace

from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.domain.snapshots import FlagRule
from app.modules.fund.ports.drafts import MutableFund

VIEW = FlagRule("Вид", False, False, frozenset({1, 2, 3}))
OPTIONS = FlagRule("Удобства", True, False, frozenset({4, 5}))


def _fund(flags):
    room = dict(label="101", category_id=1, group_id=None, floor="1", area=None, bedrooms=None,
                capacity=None, linked_unit_id=None)
    return MutableFund({"category": {}, "group": {}, "unit": {7: room}}, {7: flags})


def _transfer(base, draft, future):
    version = SimpleNamespace(id=3, valid_from=dt.date(2093, 3, 1))
    result = fd.PublishResult(version)
    later = _fund(future)
    changed = fd._propagate(_fund(base), _fund(draft), later, version, result, [VIEW, OPTIONS])
    return later.flags[7], changed, result


def test_preserve_future_single_choice():
    flags, changed, result = _transfer({1}, {3}, {2})
    assert flags == {2}, flags
    assert not changed and not result.propagated
    assert len(result.kept) == 1 and result.kept[0]["value"] == [2]
    assert result.kept[0]["id"] == 7 and "Вид" in result.kept[0]["reason"]


def test_preserve_future_clear_and_merge_multi_choice():
    flags, changed, result = _transfer({1}, {3, 4, 6}, {5})
    assert flags == {4, 5, 6}
    assert changed and len(result.kept) == 1
    assert [row["flag_id"] for row in result.propagated] == [4, 6]


def test_transfer_single_choice_if_unchanged():
    flags, changed, result = _transfer({1}, {3}, {1})
    assert flags == {3} and changed and not result.kept


def test_already_matching_future_choice_needs_no_report():
    flags, changed, result = _transfer({1}, {3}, {3})
    assert flags == {3} and not changed and not result.kept


def test_unrelated_edit_leaves_single_choice_untouched():
    flags, changed, result = _transfer({1}, {1, 4}, {2})
    assert flags == {2, 4} and changed and not result.kept
