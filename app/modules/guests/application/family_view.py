"""Сценарий чтения семейного дерева карточки гостя."""

import datetime as dt
from collections.abc import Callable, Iterable
from typing import NotRequired, TypedDict

from app.core.errors import NotFound

from ..domain.contacts import format_full_name, format_phone
from ..domain.family_tree import MAX_HOPS, MAX_PEOPLE, FamilyRelation, build_graph, expand_tree
from ..domain.kinship import Person, kin_of
from ..ports.family_read import FamilyPerson, FamilyReadPort


class FamilyPersonView(TypedDict):
    id: int
    name: str
    gender: str
    special: bool
    vip_code: str
    phone: str | None
    birth_date: str | None
    can_open_card: NotRequired[bool]
    editable: NotRequired[bool]


class FamilyEdgeView(TypedDict):
    id: int
    kind: str
    a: int
    b: int
    former: bool
    marriage_start: dt.date | None
    marriage_end: dt.date | None
    editable: NotRequired[bool]


class FamilyKinView(TypedDict):
    person_id: int
    title: str
    degree: int
    via_former: bool


class FamilyView(TypedDict):
    people: list[FamilyPersonView]
    parents: list[tuple[int, int]]
    spouses: list[tuple[int, int, bool]]
    partners: list[tuple[int, int, bool]]
    links: list[FamilyEdgeView]
    kin: list[FamilyKinView]


def _person(profile: FamilyPerson, *, full: bool) -> FamilyPersonView:
    name = (format_full_name(profile.last_name, profile.first_name, profile.middle_name)
            if full else f"{profile.last_name} {profile.first_name}".strip())
    return {"id": profile.id, "name": name, "gender": profile.gender, "special": profile.special,
            "vip_code": profile.vip_code, "phone": format_phone(profile.phone) if full else None,
            "birth_date": profile.birth_date.isoformat() if full and profile.birth_date else None}


def tree_people(gid: int, touching: Callable[[set[int]], Iterable[FamilyRelation]], *,
                exclude_former: bool = False) -> dict[int, int]:
    """Загружает соседние связи по уровням, пока граф укладывается в границы карточки."""
    generations = {gid: 0}
    frontier = {gid}
    for _ in range(MAX_HOPS):
        if not frontier or len(generations) >= MAX_PEOPLE:
            break
        found = expand_tree(generations, frontier, touching(frontier), exclude_former=exclude_former)
        generations.update(found)
        frontier = set(found)
    return generations


def related_guests(reader: FamilyReadPort, sources: list[int], *, full: bool) -> list[tuple[int, str, str]]:
    """Деревья карточек с общим чтением каждого уровня, без смешивания семей.

    Лимит людей и поколения считаются отдельно от каждого корня, как в tree_people.
    Бывшие связи участвуют в построении карточки, но не дают активного родства.
    """
    trees = {gid: {gid: 0} for gid in sources}
    frontiers = {gid: {gid} for gid in sources}
    for _ in range(MAX_HOPS):
        if not frontiers:
            break
        edges = reader.touching(set().union(*frontiers.values()))
        following = {}
        for gid, frontier in frontiers.items():
            found = expand_tree(trees[gid], frontier, (edge.relation for edge in edges), exclude_former=False)
            trees[gid].update(found)
            if found and len(trees[gid]) < MAX_PEOPLE:
                following[gid] = set(found)
        frontiers = following

    ids = {person for tree in trees.values() for person in tree}
    links = reader.within(ids)
    people = {p.id: p for p in reader.profiles(ids)}
    if people.keys() != ids:
        raise NotFound("Состав семьи изменился во время чтения")
    result: list[tuple[int, str, str]] = []
    for gid, tree in trees.items():
        graph = build_graph(edge.relation for edge in links if edge.a in tree and edge.b in tree)
        kin = kin_of(gid, {pid: Person(pid, people[pid].gender) for pid in tree},
                     graph.parents, graph.spouses, partners=graph.partners)
        result.extend((k.person_id, _person(people[k.person_id], full=full)["name"], k.title)
                      for k in kin if not k.via_former)
    return result


def read_family(reader: FamilyReadPort, gid: int, *, full: bool, focus_id: int | None = None) -> FamilyView:
    """Люди и первичные связи в пределах карточки, вычисленное родство от выбранного человека."""
    ids = set(tree_people(gid, lambda ids: (edge.relation for edge in reader.touching(ids))))
    if focus_id is not None and focus_id not in ids:
        raise NotFound("Гость не найден в семейном дереве")
    links = reader.within(ids)
    people = reader.profiles(ids)
    graph = build_graph(edge.relation for edge in links)
    kin = kin_of(gid if focus_id is None else focus_id, {p.id: Person(p.id, p.gender) for p in people},
                 graph.parents, graph.spouses, partners=graph.partners)
    return {"people": [_person(profile, full=full) for profile in sorted(people, key=lambda p: p.id)],
            "parents": [(edge.b, edge.a) for edge in links if edge.kind == "parent"],
            "spouses": [(edge.a, edge.b, edge.former) for edge in links if edge.kind == "spouse"],
            "partners": [(edge.a, edge.b, edge.former) for edge in links if edge.kind == "partner"],
            "links": [{"id": edge.id, "kind": edge.kind, "a": edge.a, "b": edge.b, "former": edge.former,
                       "marriage_start": edge.marriage_start, "marriage_end": edge.marriage_end} for edge in links],
            "kin": [{"person_id": k.person_id, "title": k.title, "degree": k.degree, "via_former": k.via_former}
                    for k in kin]}
