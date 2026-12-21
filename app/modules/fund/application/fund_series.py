"""Массовые действия с черновиком. Вход — явный список после предпросмотра."""
from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from app.core.principal import Principal

from ..domain.snapshots import assigned_flags
from ..ports.drafts import DraftStore, SeriesRow
from . import fund_drafts as fd
from .fund import FundConflict, FundError
from .fund_forms import DraftRevisionIn, UnitFields, UnitMeasuresIn


class SeriesItem(UnitFields, UnitMeasuresIn):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    flags: list[int] = []
    linked_label: str | None = Field(None, min_length=1, max_length=40)


class SeriesIn(DraftRevisionIn):
    model_config = ConfigDict(extra="forbid")
    units: list[SeriesItem] = Field(min_length=1, max_length=3000)


class _Selection(DraftRevisionIn):
    model_config = ConfigDict(extra="forbid")
    unit_ids: list[int] = Field(min_length=1, max_length=3000)


class AssignFeaturesIn(_Selection):
    flags: list[int] = Field(min_length=1)
    remove: bool = False


class ChangeCategoryIn(_Selection):
    action: Literal["keep"]
    category_id: int


class ChangeFlagsIn(_Selection):
    action: Literal["add", "remove"]
    flags: list[int] = Field(min_length=1)


class ReplaceFlagsIn(_Selection):
    action: Literal["replace"]
    flags: list[int]


class ChangeCategoryFlagsIn(ChangeFlagsIn):
    category_id: int


class ReplaceCategoryFlagsIn(ReplaceFlagsIn):
    category_id: int


AssignmentIn = (AssignFeaturesIn | ChangeCategoryIn | ChangeFlagsIn | ReplaceFlagsIn
                | ChangeCategoryFlagsIn | ReplaceCategoryFlagsIn)


def _selections(db: DraftStore) -> tuple[set[int], dict[int, int]]:
    single = {g.id for g in db.flag_groups() if not g.multiple}
    flags = db.flags()
    return ({f.id for f in flags if not f.archived},
            {f.id: f.group_id for f in flags if f.group_id is not None and f.group_id in single})


def _check(flags: set[int], active: set[int], single: dict[int, int]) -> None:
    if flags - active:
        raise FundError("Особенность отсутствует или в архиве. Обновите список.")
    groups = [single[f] for f in flags if f in single]
    if len(groups) != len(set(groups)):
        raise FundError("В группе с одиночным выбором можно указать только одну особенность.")


def create_series(db: DraftStore, principal: Principal, data: SeriesIn) -> dict:
    with db.transaction():
        draft = fd.require_draft(db, data.draft_id, data.rev)
        snap = db.snapshot(draft.id)
        taken = {u.label.casefold() for u in snap.units.values()}
        active, single = _selections(db)
        rows = []
        for item in data.units:
            key = item.label.casefold()
            if key in taken:
                raise FundConflict(f"Обозначение «{item.label}» уже занято.")
            taken.add(key)
            if item.category_id not in snap.categories:
                raise FundError("Категории нет в черновике.")
            if item.group_id is not None and item.group_id not in snap.groups:
                raise FundError("Узла нет в черновике.")
            _check(set(item.flags), active, single)
            rows.append(SeriesRow(item.label, item.category_id, item.group_id, item.floor,
                                  item.area, item.bedrooms, item.capacity, frozenset(item.flags)))
        ids = db.create_series(draft.id, rows)
        by_label = {row.label: uid for row, uid in zip(rows, ids, strict=True)}
        doors: dict[str, str] = {}
        for item, uid in zip(data.units, ids, strict=True):
            if item.linked_label is not None:
                if item.linked_label not in by_label:
                    raise FundError("Для соединительной двери выберите оба номера.")
                a, b = item.label, item.linked_label
                if doors.setdefault(a, b) != b or doors.setdefault(b, a) != a:
                    raise FundError("У номера может быть только одна соединительная дверь.")
                fd.set_unit_details(db, draft.id, uid, {"linked_unit_id": by_label[item.linked_label]})
        fd.bump(draft)
        db.audit(principal, "stays_fund_version", f"fund_draft:{draft.id}", {"series": ids})
        return {"rev": draft.rev, "ids": ids}


def assign_features(db: DraftStore, principal: Principal, data: AssignmentIn) -> dict[str, int]:
    with db.transaction():
        draft = fd.require_draft(db, data.draft_id, data.rev)
        snap = db.snapshot(draft.id)
        ids = set(data.unit_ids)
        if ids - snap.units.keys():
            raise FundError("Объекта нет в черновике.")
        category = None
        if isinstance(data, (ChangeCategoryIn, ChangeCategoryFlagsIn, ReplaceCategoryFlagsIn)):
            category = data.category_id
            if category not in snap.categories:
                raise FundError("Категории нет в черновике.")

        drops: dict[int, set[int]] = {}
        additions: list[tuple[int, int]] = []
        if not isinstance(data, ChangeCategoryIn):
            action: Literal["add", "remove", "replace"]
            if isinstance(data, AssignFeaturesIn):
                action = "remove" if data.remove else "add"
            else:
                action = data.action
            flags = set(data.flags)
            active, single = _selections(db)
            _check(flags, active, single)
            for uid in ids:
                have = snap.units[uid].flags
                result = assigned_flags(have, flags, action, single)
                if drop := set(have - result):
                    drops[uid] = drop
                additions.extend((uid, f) for f in result - have)

        if category is not None:
            db.assign_category(draft.id, ids, category)
        for uid, removed in drops.items():
            db.remove_flags(draft.id, uid, removed)
        db.add_flags(draft.id, additions)
        fd.bump(draft)
        db.audit(principal, "stays_fund_version", f"fund_draft:{draft.id}", data.model_dump())
        return {"rev": draft.rev}
