"""Family tree rules run against a read port with synthetic data."""

from datetime import date

import pytest

from app.core.errors import NotFound
from app.modules.guests.application.family_view import read_family, tree_people
from app.modules.guests.domain.family_tree import build_graph
from app.modules.guests.ports.family_read import FamilyEdge, FamilyPerson


class FamilyReader:
    def __init__(self):
        self.edges = [
            FamilyEdge(5, "parent", 1, 3, False, None, None),
            FamilyEdge(6, "partner", 1, 2, True, None, None),
        ]
        self.profile_reads = 0

    def touching(self, ids):
        return [edge for edge in self.edges if edge.a in ids or edge.b in ids]

    def within(self, ids):
        return [edge for edge in self.edges if edge.a in ids and edge.b in ids]

    def profiles(self, ids):
        self.profile_reads += 1
        return [person for person in [
            FamilyPerson(3, "Сидоров", "Иван", "", "", None, "m", False, ""),
            FamilyPerson(2, "Петрова", "Анна", "", "", None, "f", False, ""),
            FamilyPerson(1, "Сидоров", "Пётр", "Иванович", "+79161234567", date(1970, 4, 1), "m", True, "03"),
        ] if person.id in ids]


def test_family_private_profile_fields_and_former_relation():
    reader = FamilyReader()
    names = read_family(reader, 1, full=False, focus_id=2)
    assert [person["id"] for person in names["people"]] == [1, 2, 3]
    assert names["parents"] == [(3, 1)]
    assert names["partners"] == [(1, 2, True)]
    assert names["people"][0] == {"id": 1, "name": "Сидоров Пётр", "gender": "m", "special": True,
                                  "vip_code": "03", "phone": None, "birth_date": None}
    assert names["kin"] == [{"person_id": 1, "title": "бывший партнёр", "degree": 0, "via_former": True}]

    full = read_family(reader, 1, full=True)
    first = full["people"][0]
    assert (first["name"], first["phone"], first["birth_date"]) == (
        "Сидоров Пётр Иванович", "+7 916 123-45-67", "1970-04-01",
    )
    assert full["people"][2]["birth_date"] is None
    assert full["links"][1]["marriage_end"] is None


def test_unrelated_focus_is_rejected_before_reading_profiles():
    reader = FamilyReader()
    with pytest.raises(NotFound, match="Гость не найден в семейном дереве"):
        read_family(reader, 1, full=True, focus_id=9)
    assert reader.profile_reads == 0


@pytest.mark.parametrize(("kind", "last"), [("parent", 4), ("partner", 7)])
def test_tree_limits_generations_and_number_of_link_steps(kind, last):
    relations = [(member + 1, member, kind, False) for member in range(1, 10)]

    def touching(ids):
        return (edge for edge in relations if edge[0] in ids or edge[1] in ids)

    assert list(tree_people(1, touching)) == list(range(1, last + 1))


def test_tree_limits_size_in_link_order_and_can_exclude_former_partners():
    relations = [(1, member, "partner", member == 2) for member in range(2, 205)]

    def touching(ids):
        return (edge for edge in relations if edge[0] in ids or edge[1] in ids)

    assert list(tree_people(1, touching)) == list(range(1, 201))
    assert list(tree_people(1, touching, exclude_former=True)) == [1, *range(3, 202)]


def test_marriage_is_symmetric_and_separate_from_partnership():
    graph = build_graph([(1, 2, "spouse", True), (1, 3, "partner", False)])
    assert graph.spouses == {1: ((2, True),), 2: ((1, True),)}
    assert graph.partners == {1: ((3, False),), 3: ((1, False),)}
