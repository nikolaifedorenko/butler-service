"""Имена свойственников и допустимость ссылок, которые строят семейное дерево."""

import pytest

from app.modules.guests.domain.family_tree import build_graph
from app.modules.guests.domain.kinship import Person, check_parent, check_partner, check_spouse, kin_of


@pytest.mark.parametrize("former", [False, True], ids=["current-partner", "former-partner"])
def test_child_sibling_and_partner_relatives_use_their_own_live_links(former):
    graph = build_graph([
        (1, 2, "parent", False), (4, 1, "parent", False), (4, 3, "parent", False),
        (6, 5, "parent", False), (6, 7, "parent", False), (1, 5, "partner", former),
        (2, 12, "partner", False), (2, 13, "partner", True),
        (3, 9, "spouse", True), (3, 10, "partner", False), (3, 11, "partner", True),
        (7, 14, "partner", False), (7, 15, "partner", True), (7, 5, "partner", False),
    ])
    people = {6: Person(6, "f"), 7: Person(7, "m")}
    found = {kin.person_id: kin for kin in kin_of(1, people, graph.parents, graph.spouses, partners=graph.partners)}
    assert found[12].title == "партнёр ребёнка" and found[12].via == (2,)
    assert found[10].title == "партнёр сиблинга" and found[10].via == (4, 3)
    assert found[5].title == ("бывший партнёр" if former else "партнёр")
    assert (found[6].title, found[6].via_former) == ("мать партнёра", former)
    assert (found[7].title, found[7].via_former) == ("брат партнёра", former)
    assert (found[14].title, found[14].via, found[14].via_former) == ("партнёр сиблинга партнёра", (5, 6, 7), former)
    assert {9, 11, 13, 15}.isdisjoint(found)


def test_partnership_of_spouses_sibling_is_named_from_the_spouse():
    graph = build_graph([
        (1, 2, "spouse", False), (3, 2, "parent", False),
        (3, 4, "parent", False), (4, 5, "partner", False),
    ])
    relatives = kin_of(1, {}, graph.parents, graph.spouses, partners=graph.partners)
    relative = next(kin for kin in relatives if kin.person_id == 5)
    assert (relative.title, relative.via) == ("партнёр сиблинга супруга(и)", (2, 3, 4))


def test_rechecking_an_existing_parent_is_valid_even_with_two_parents():
    graph = build_graph([(1, 3, "parent", False), (2, 3, "parent", False)])
    assert check_parent(3, 1, graph) is None
    assert check_parent(3, 4, graph) == "У ребёнка не больше двух родителей"


@pytest.mark.parametrize(("check", "self_error", "ancestor_error"), [
    (check_spouse, "Гость не может быть супругом самому себе", "Супругом нельзя сделать своего предка или потомка"),
    (check_partner, "Гость не может быть партнёром самому себе", "Партнёром нельзя сделать своего предка или потомка"),
])
def test_person_cannot_be_their_own_spouse_or_have_ancestor_as_partner(check, self_error, ancestor_error):
    graph = build_graph([(1, 2, "parent", False), (2, 3, "parent", False)])
    assert check(1, 1, graph) == self_error
    assert check(3, 1, graph) == check(1, 3, graph) == ancestor_error
    assert check(1, 4, graph) is None
