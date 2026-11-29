"""Семейное дерево гостей (спека addendum §4): загрузка графа первичных связей «родитель /
супруг / партнёр» из базы, граф семьи для карточки и родственники среди проживающих. Названия
родства — domain/kinship.py. Ничего не коммитит."""
from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import NotFound

from ..adapters.orm import Guest, GuestLink
from ..domain.contacts import format_phone
from ..domain.kinship import FamilyGraph, Person, children_of, kin_of
from .vip_codes import code_texts

FAMILY_KINDS = ("parent", "spouse", "partner")
GENERATIONS = 3          # граф карточки: до прадедов и правнуков (§4)
MAX_HOPS = 6             # двоюродные и свояк — 4 шага; с запасом
MAX_PEOPLE = 200


def _links_touching(db: Session, ids: set[int]) -> list[GuestLink]:
    return list(db.scalars(select(GuestLink).where(
        GuestLink.kind.in_(FAMILY_KINDS),
        or_(GuestLink.guest_a_id.in_(ids), GuestLink.guest_b_id.in_(ids))).order_by(GuestLink.id)))


def graph_of(links) -> FamilyGraph:
    """links — GuestLink или кортежи (a, b, kind, former)."""
    parents: dict[int, tuple[int, ...]] = {}
    spouses: dict[int, tuple[tuple[int, bool], ...]] = {}
    partners: dict[int, tuple[tuple[int, bool], ...]] = {}
    for ln in links:
        a, b, kind, former = ((ln.guest_a_id, ln.guest_b_id, ln.kind, ln.former) if isinstance(ln, GuestLink)
                              else ln)
        if kind == "parent":
            parents[b] = (*parents.get(b, ()), a)
        elif kind == "partner":
            partners[a] = (*partners.get(a, ()), (b, former))
            partners[b] = (*partners.get(b, ()), (a, former))
        else:
            spouses[a] = (*spouses.get(a, ()), (b, former))
            spouses[b] = (*spouses.get(b, ()), (a, former))
    return FamilyGraph(parents=parents, spouses=spouses, partners=partners)


def family_links(db: Session, seeds: set[int]) -> list[GuestLink]:
    """Семейные связи всего связного графа семьи seeds, по id."""
    seen, frontier, links = set(seeds), set(seeds), {}
    while frontier:
        nxt = set()
        for ln in _links_touching(db, frontier):
            links[ln.id] = ln
            nxt |= {ln.guest_a_id, ln.guest_b_id} - seen
        seen |= nxt
        frontier = nxt
    return [links[k] for k in sorted(links)]


def family_graph(db: Session, seeds: set[int]) -> FamilyGraph:
    """Связный граф семьи seeds целиком — для проверок «не стать своим предком» и т. п."""
    return graph_of(family_links(db, seeds))


def _tree_people(gid: int, touching, former_ends: bool = False) -> dict[int, int]:
    """Люди графа карточки: человек → поколение относительно гостя (вверх +, вниз −), в
    пределах GENERATIONS и MAX_HOPS шагов, не больше MAX_PEOPLE. touching(люди) — семейные
    связи (a, b, kind, former) любого из них (parent — a родитель b). former_ends — бывший
    супруг остаётся в историческом графе; при former_ends бывшие рёбра полностью исключаются
    из активного состава брони."""
    gen = {gid: 0}
    frontier = {gid}
    for _ in range(MAX_HOPS):
        if not frontier or len(gen) >= MAX_PEOPLE:
            break
        nxt = set()
        for a, b, kind, former in touching(frontier):
            for me, other, delta in ((a, b, -1), (b, a, 1)):
                if me not in frontier or other in gen:
                    continue
                if former_ends and former:
                    continue
                g = gen[me] + (delta if kind == "parent" else 0)
                if abs(g) <= GENERATIONS and len(gen) < MAX_PEOPLE:
                    gen[other] = g
                    nxt.add(other)
        frontier = nxt
    return gen


def _family_people(db: Session, gid: int) -> dict[int, int]:
    return _tree_people(gid, lambda ids: ((ln.guest_a_id, ln.guest_b_id, ln.kind, ln.former)
                                          for ln in _links_touching(db, ids)))


def full_name(g: Guest) -> str:
    return " ".join(p for p in (g.last_name, g.first_name, g.middle_name) if p)


def family(db: Session, gid: int, *, full: bool, focus_id: int | None = None) -> dict:
    """Граф семьи для карточки гостя: люди, первичные связи (links — с id для редактора: parent —
    a родитель b), вычисленные родственники.
    Без ``full`` (уровень «с фамилиями») — фамилия и имя; с ``full`` — ФИО, телефон, дата рождения (§4)."""
    ids = set(_family_people(db, gid))
    if focus_id is not None and focus_id not in ids:
        raise NotFound("Гость не найден в семейном дереве")
    links = list(db.scalars(select(GuestLink).where(
        GuestLink.kind.in_(FAMILY_KINDS), GuestLink.guest_a_id.in_(ids), GuestLink.guest_b_id.in_(ids))
        .order_by(GuestLink.id)))
    people = {g.id: g for g in db.scalars(select(Guest).where(Guest.id.in_(ids)))}
    graph = graph_of(links)
    codes = code_texts(db) if any(g.vip_code_id for g in people.values()) else {}

    def person(g: Guest) -> dict:
        out = {"id": g.id, "name": full_name(g) if full else f"{g.last_name} {g.first_name}".strip(),
               "gender": g.gender, "special": bool(g.special),
               "vip_code": codes.get(g.vip_code_id, ("", False))[0] if g.vip_code_id else ""}
        if full:
            out |= {"phone": format_phone(g.phone), "birth_date": g.birth_date.isoformat() if g.birth_date else None}
        return out

    kin = kin_of(focus_id if focus_id is not None else gid, {i: Person(i, g.gender) for i, g in people.items()}, graph.parents, graph.spouses,
                 partners=graph.partners)
    return {"people": [person(people[i]) for i in sorted(people)],
            "parents": [[ln.guest_b_id, ln.guest_a_id] for ln in links if ln.kind == "parent"],
            "spouses": [[ln.guest_a_id, ln.guest_b_id, ln.former] for ln in links if ln.kind == "spouse"],
            "partners": [[ln.guest_a_id, ln.guest_b_id, ln.former] for ln in links if ln.kind == "partner"],
            "links": [{"id": ln.id, "kind": ln.kind, "a": ln.guest_a_id, "b": ln.guest_b_id, "former": ln.former,
                       "marriage_start": ln.marriage_start, "marriage_end": ln.marriage_end}
                      for ln in links],
            "kin": [{"person_id": k.person_id, "title": k.title, "degree": k.degree, "via_former": k.via_former}
                    for k in kin]}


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
    by_person: dict[int, list[tuple[int, tuple[int, int, str, bool]]]] = {}
    for n, (a, b, kind, former) in enumerate(rows):
        for x in (a, b):
            by_person.setdefault(x, []).append((n, (a, b, kind, bool(former))))

    def touching(ids: set[int]) -> list[tuple[int, int, str, bool]]:
        # по порядку связей, как в базе (_links_touching): граф карточки тот же
        return [ln for _, ln in sorted({e for x in ids for e in by_person.get(x, ())})]

    def kin(pid: int) -> set[int]:
        return {k.person_id for k in kin_of(pid, {}, graph.parents, graph.spouses, children,
                                            partners=graph.partners) if not k.via_former}

    found: set[int] = set()
    for p in present:
        found |= (set(_tree_people(p, touching, former_ends=True)) | kin(p)) & candidates
    for c in candidates - found:
        if kin(c) & present:
            found.add(c)
    return found
