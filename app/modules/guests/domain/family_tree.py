"""Состав семейного дерева и граф первичных семейных связей."""
from collections.abc import Iterable, Mapping

from .kinship import FamilyGraph

FAMILY_KINDS = ("parent", "spouse", "partner")
GENERATIONS = 3
MAX_HOPS = 6
MAX_PEOPLE = 200

type FamilyRelation = tuple[int, int, str, bool]


def build_graph(links: Iterable[FamilyRelation]) -> FamilyGraph:
    parents: dict[int, tuple[int, ...]] = {}
    spouses: dict[int, tuple[tuple[int, bool], ...]] = {}
    partners: dict[int, tuple[tuple[int, bool], ...]] = {}
    for a, b, kind, former in links:
        if kind == "parent":
            parents[b] = (*parents.get(b, ()), a)
        elif kind == "partner":
            partners[a] = (*partners.get(a, ()), (b, former))
            partners[b] = (*partners.get(b, ()), (a, former))
        else:
            spouses[a] = (*spouses.get(a, ()), (b, former))
            spouses[b] = (*spouses.get(b, ()), (a, former))
    return FamilyGraph(parents=parents, spouses=spouses, partners=partners)


def expand_tree(generations: Mapping[int, int], frontier: set[int], links: Iterable[FamilyRelation], *,
                exclude_former: bool) -> dict[int, int]:
    """Новые люди и поколения за один шаг, в порядке связей. Родитель на поколение выше."""
    found: dict[int, int] = {}
    for a, b, kind, former in links:
        if exclude_former and former:
            continue
        for member, other, delta in ((a, b, -1), (b, a, 1)):
            if member not in frontier or other in generations or other in found:
                continue
            generation = generations[member] + (delta if kind == "parent" else 0)
            if abs(generation) <= GENERATIONS and len(generations) + len(found) < MAX_PEOPLE:
                found[other] = generation
    return found
