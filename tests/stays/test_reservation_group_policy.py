"""Правила выбора группы совместного проживания."""
import pytest

from app.modules.stays.domain.reservation_groups import GroupCandidate, JoinGroupPlan, JoinGroupRuleError, plan_join


def candidate(rid, *, group=None, status="confirmed", category=5):
    return GroupCandidate(rid, status=status, category_id=category, group_id=group)


def test_new_group_includes_all_selected_bookings_in_request_order():
    assert plan_join([candidate(17), candidate(11)]) == JoinGroupPlan(None, (17, 11))


def test_first_existing_group_wins_and_its_own_members_are_untouched():
    a, b, c, d = candidate(1), candidate(2, group=7), candidate(3, group=4), candidate(4, group=7)
    assert plan_join([a, b, c, d]) == JoinGroupPlan(7, (1, 3))
    assert plan_join([a, c, b, d]) == JoinGroupPlan(4, (1, 2, 4))
    assert plan_join([b, d]) == JoinGroupPlan(7, ())


@pytest.mark.parametrize(("bookings", "message"), [
    ([candidate(1)], "Укажите хотя бы две брони"),
    ([None, candidate(2, status="cancelled")], "Укажите хотя бы две брони"),
    ([candidate(1), candidate(2, status="cancelled", category=6)],
     "Отменённую бронь и «не заехал» в группу не включить"),
    ([candidate(1), candidate(2, status="no_show")], "Отменённую бронь и «не заехал» в группу не включить"),
    ([candidate(1), candidate(2, category=6)], "Совместное проживание — брони одной категории"),
])
def test_join_rejects_missing_inactive_and_different_category(bookings, message):
    with pytest.raises(JoinGroupRuleError, match=message):
        plan_join(bookings)
