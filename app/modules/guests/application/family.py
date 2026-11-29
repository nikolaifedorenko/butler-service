"""Семейное дерево гостей (спека addendum §4): загрузка графа первичных связей «родитель /
супруг / партнёр» из базы, граф семьи для карточки и родственники среди проживающих. Названия
родства — domain/kinship.py. Ничего не коммитит."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from ..adapters.family_read import SqlFamilyReader, links_touching
from ..adapters.orm import Guest, GuestLink
from ..domain.contacts import format_full_name
from ..domain.family_tree import FAMILY_KINDS, FamilyRelation, build_graph
from ..domain.kinship import FamilyGraph, Person, children_of, kin_of
from .family_view import FamilyView, read_family, tree_people


def graph_of(links: Iterable[GuestLink | FamilyRelation]) -> FamilyGraph:
    return build_graph((ln.guest_a_id, ln.guest_b_id, ln.kind, ln.former) if isinstance(ln, GuestLink)
                       else ln for ln in links)


def family_links(db: Session, seeds: set[int]) -> list[GuestLink]:
    """Семейные связи всего связного графа семьи seeds, по id."""
    seen, frontier, links = set(seeds), set(seeds), {}
    while frontier:
        nxt = set()
        for ln in links_touching(db, frontier):
            links[ln.id] = ln
            nxt |= {ln.guest_a_id, ln.guest_b_id} - seen
        seen |= nxt
        frontier = nxt
    return [links[k] for k in sorted(links)]


def family_graph(db: Session, seeds: set[int]) -> FamilyGraph:
    """Связный граф семьи seeds целиком — для проверок «не стать своим предком» и т. п."""
    return graph_of(family_links(db, seeds))


def full_name(g: Guest) -> str:
    return format_full_name(g.last_name, g.first_name, g.middle_name)


def family(db: Session, gid: int, *, full: bool, focus_id: int | None = None) -> FamilyView:
    return read_family(SqlFamilyReader(db), gid, full=full, focus_id=focus_id)


def kin_among(db: Session, present: set[int], seeds: set[int] | None = None) -> dict[int, list[tuple[int, str]]]:
    """Родственники среди проживающих present (табло дня, карточка брони, §4): гость из seeds
    (по умолчанию — все present) → [(родственник из present, кем он приходится гостю)].
    Один запрос: все семейные связи с полом обеих сторон (бюджет SQL табло, §10) — первичных
    связей немного, обход — в памяти."""
    seeds = present if seeds is None else seeds
    if not seeds:
        return {}
    ga, gb = aliased(Guest), aliased(Guest)
    rows = db.execute(select(GuestLink.guest_a_id, GuestLink.guest_b_id, GuestLink.kind, GuestLink.former,
                             ga.gender, gb.gender)
                      .join(ga, ga.id == GuestLink.guest_a_id).join(gb, gb.id == GuestLink.guest_b_id)
                      .where(GuestLink.kind.in_(FAMILY_KINDS))).all()
    graph = graph_of((a, b, kind, former) for a, b, kind, former, _, _ in rows)
    people = {i: Person(i, g) for a, b, _, _, g_a, g_b in rows for i, g in ((a, g_a), (b, g_b))}
    children = children_of(graph.parents)
    out: dict[int, list[tuple[int, str]]] = {}
    for gid in sorted(seeds & set(people)):
        # на табло — только действующая родня: родня бывших браков помечена via_former
        # и остаётся в карточке гостя, а не в оперативном списке проживающих
        rel = [(k.person_id, k.title) for k in kin_of(gid, people, graph.parents, graph.spouses, children,
                                                      partners=graph.partners)
               if k.person_id in present and not k.via_former]
        if rel:
            out[gid] = rel
    return out


def relatives_among(db: Session, present: set[int], candidates: set[int]) -> set[int]:
    """Кто из candidates — родня кого-то из present по семейному дереву (часть 4 §3, состав
    брони): в дереве его карточки (до GENERATIONS поколений, через браки — как видит батлер) или
    вычисленный родственник по domain/kinship (в любую сторону: «бабушка жены», «внук»).
    Бывшие супруги/партнёры и former-only ветки остаются в истории, но не входят в активный состав.
    Читаются только связи семей present и candidates (связный граф, family_links): родство вне
    их семей ответа не меняет; обход — в памяти."""
    if not present or not candidates:
        return set()
    rows = [(ln.guest_a_id, ln.guest_b_id, ln.kind, ln.former) for ln in family_links(db, present | candidates)]
    graph = graph_of(rows)
    children = children_of(graph.parents)
    by_person: dict[int, list[tuple[int, FamilyRelation]]] = {}
    for n, (a, b, kind, former) in enumerate(rows):
        for x in (a, b):
            by_person.setdefault(x, []).append((n, (a, b, kind, bool(former))))

    def touching(ids: set[int]) -> list[FamilyRelation]:
        # по порядку связей, как в базе (links_touching): граф карточки тот же
        return [ln for _, ln in sorted({e for x in ids for e in by_person.get(x, ())})]

    def kin(pid: int) -> set[int]:
        return {k.person_id for k in kin_of(pid, {}, graph.parents, graph.spouses, children,
                                            partners=graph.partners) if not k.via_former}

    found: set[int] = set()
    for p in present:
        found |= (set(tree_people(p, touching, exclude_former=True)) | kin(p)) & candidates
    for c in candidates - found:
        if kin(c) & present:
            found.add(c)
    return found
