"""Состав фонда, временные границы версий и сравнение состояния без доступа к хранилищу."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Literal

INITIAL_DATE = dt.date(2000, 1, 1)


@dataclass(frozen=True)
class CategoryInfo:
    id: int
    code: str
    title: str
    kind_id: int
    weight: float
    escorted: bool
    sort_order: int
    kind_title: str = ""        # название вида из справочника (для файла фонда и подписей)


@dataclass(frozen=True)
class GroupInfo:
    id: int
    parent_id: int | None
    title: str
    sort_order: int
    path: tuple[int, ...]       # id от корня, включая сам узел
    escorted: bool = False      # узел «с сопровождением»: наследуется всей веткой


@dataclass(frozen=True)
class FlagRule:
    title: str
    multiple: bool
    required: bool
    members: frozenset[int]

    def violation(self, selected: set[int] | frozenset[int]) -> str | None:
        count = len(self.members & selected)
        if self.required and not count:
            return f"выберите особенность в группе «{self.title}»"
        if not self.multiple and count > 1:
            return f"в группе «{self.title}» можно выбрать только одну особенность"
        return None


@dataclass(frozen=True)
class UnitInfo:
    id: int
    label: str
    category_id: int
    group_id: int | None
    floor: str
    flags: frozenset[int]
    area: float | None = None
    bedrooms: int | None = None
    capacity: int | None = None
    linked_unit_id: int | None = None


@dataclass(frozen=True)
class FundSnapshot:
    version_id: int
    valid_from: dt.date
    categories: dict[int, CategoryInfo]
    groups: dict[int, GroupInfo]
    units: dict[int, UnitInfo]

    def branch(self, group_id: int) -> set[int]:
        """Узел и все его потомки."""
        return {g.id for g in self.groups.values() if group_id in g.path}

    def path_titles(self, group_id: int) -> tuple[str, ...]:
        return tuple(self.groups[i].title for i in self.groups[group_id].path)

    def unit_path(self, unit_id: int | None) -> tuple[int, ...]:
        """Путь узла объекта от корня; объект без узла (или не в фонде) — пустой путь."""
        u = self.units.get(unit_id) if unit_id is not None else None
        if u is None or u.group_id is None or u.group_id not in self.groups:
            return ()
        return self.groups[u.group_id].path

    def unit_escorted(self, unit_id: int | None) -> bool:
        """Объект «с сопровождением»: его категория escorted или любой узел на пути объекта escorted."""
        u = self.units.get(unit_id) if unit_id is not None else None
        if u is None:
            return False
        cat = self.categories.get(u.category_id)
        return bool(cat is not None and cat.escorted) or any(self.groups[g].escorted for g in self.unit_path(unit_id))


def boundary_pos(d: dt.date) -> int:
    """Позиция границы версии с valid_from = d: вечер (PM) этого дня."""
    return d.toordinal() * 2 + 1


def fund_day(p: int) -> dt.date:
    """Сутки, чей фонд действует в половинке p: версия с valid_from D — с вечера D, утро D — ещё
    фонд D-1. Часть брони между границами версий целиком в одном фонде: её объект и категорию
    читают по fund_day(start_pos) — утренняя часть дня версии — по прежней версии."""
    return dt.date.fromordinal((p - 1) // 2)


@dataclass
class FundDiff:
    units: list[dict] = field(default_factory=list)
    categories: list[dict] = field(default_factory=list)
    groups: list[dict] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.units or self.categories or self.groups or self.flags)


def _entries(before: dict[int, dict], after: dict[int, dict]) -> list[dict]:
    out = []
    for i in sorted(before.keys() | after.keys()):
        if i not in before:
            out.append({"id": i, "kind": "added", "before": {}, "after": after[i]})
        elif i not in after:
            out.append({"id": i, "kind": "retired", "before": before[i], "after": {}})
        elif before[i] != after[i]:
            out.append({"id": i, "kind": "changed", "before": before[i], "after": after[i]})
    return out


def _plain(s: FundSnapshot):
    def cat(c):
        return {"code": c.code, "title": c.title, "kind_id": c.kind_id, "weight": c.weight,
                "escorted": c.escorted, "sort_order": c.sort_order}

    def grp(g):
        return {"parent_id": g.parent_id, "title": g.title, "sort_order": g.sort_order, "escorted": g.escorted}

    def unit(u):
        return {"label": u.label, "category_id": u.category_id, "group_id": u.group_id, "floor": u.floor,
                "area": u.area, "bedrooms": u.bedrooms, "capacity": u.capacity, "linked_unit_id": u.linked_unit_id}
    return ({i: cat(c) for i, c in s.categories.items()}, {i: grp(g) for i, g in s.groups.items()},
            {i: unit(u) for i, u in s.units.items()}, {i: sorted(u.flags) for i, u in s.units.items()})


def compare(base: FundSnapshot, other: FundSnapshot) -> FundDiff:
    bc, bg, bu, bf = _plain(base)
    oc, og, ou, of = _plain(other)
    units = _entries(bu, ou)
    for e in units:
        if e["kind"] != "changed":                     # у нового / выведенного объекта флаги в карточке
            side = bf if e["kind"] == "retired" else of
            e["before" if e["kind"] == "retired" else "after"]["flags"] = side[e["id"]]
    flags = [{"id": i, "kind": "changed", "before": {"flags": bf[i]}, "after": {"flags": of[i]}}
             for i in sorted(bf.keys() & of.keys()) if bf[i] != of[i]]
    return FundDiff(units=units, categories=_entries(bc, oc), groups=_entries(bg, og), flags=flags)


def group_depth(groups: dict[int, dict], gid: int | None) -> int:
    """Глубина узла для переноса и записи снимка от корня к потомкам."""
    n, seen = 0, set()
    while gid is not None and gid in groups and gid not in seen:
        seen.add(gid)
        gid, n = groups[gid]["parent_id"], n + 1
    return n


def assigned_flags(
    current: frozenset[int], flags: set[int], action: Literal["add", "remove", "replace"], single: dict[int, int],
) -> set[int]:
    """Добавление в одиночную группу заменяет её прежнее значение."""
    if action == "replace":
        return flags
    if action == "remove":
        return set(current - flags)
    changed = {single[f] for f in flags if f in single}
    return flags | {f for f in current if single.get(f) not in changed}
