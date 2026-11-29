"""Решения для частей закрепления независимо от базы."""
from app.modules.stays.domain.reservation_placement import PinChanges, PinState, plan_pin


def test_unchanged_pin_keeps_released_and_past_parts():
    parts = {
        0: PinState(unit_id=12, pinned=True),
        1: PinState(unit_id=None, pinned=True, pin_unit_id=14),
        2: PinState(unit_id=16, pinned=False),
        3: PinState(unit_id=17, pinned=True),
    }
    assert plan_pin(parts, [1, 2], 14) == PinChanges()


def test_new_pin_targets_only_live_parts_including_unwritten_parts():
    parts = {0: PinState(unit_id=12, pinned=True), 1: PinState(unit_id=13, pinned=True)}
    assert plan_pin(parts, [1, 2], 15) == PinChanges(assignments=((1, 15), (2, 15)))
    assert plan_pin(parts, [], 15) == PinChanges()


def test_auto_clears_pin_flags_on_past_and_live_parts():
    parts = {0: PinState(unit_id=12, pinned=True), 1: PinState(unit_id=13, pinned=True),
             2: PinState(unit_id=14, pinned=False)}
    assert plan_pin(parts, [1, 2], None) == PinChanges(clear_ids=(0, 1))


def test_empty_or_already_automatic_needs_no_write():
    assert plan_pin({}, [0], None) == PinChanges()
    assert plan_pin({0: PinState(unit_id=12, pinned=False)}, [0], None) == PinChanges()


def test_only_past_pin_is_the_fallback_when_no_live_part_is_pinned():
    parts = {0: PinState(unit_id=12, pinned=True), 1: PinState(unit_id=13, pinned=True),
             2: PinState(unit_id=14, pinned=False)}
    assert plan_pin(parts, [2], 13) == PinChanges()
    assert plan_pin(parts, [2], 12) == PinChanges(assignments=((2, 12),))
