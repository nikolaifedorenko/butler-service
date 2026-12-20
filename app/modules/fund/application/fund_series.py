"""Массовые действия с черновиком. Вход — явный список после предпросмотра."""
from __future__ import annotations

from pydantic import ConfigDict, Field

from app.core.principal import Principal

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


class AssignFeaturesIn(DraftRevisionIn):
    model_config = ConfigDict(extra="forbid")
    unit_ids: list[int] = Field(min_length=1, max_length=3000)
    flags: list[int] = Field(min_length=1)
    remove: bool = False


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


def assign_features(db: DraftStore, principal: Principal, data: AssignFeaturesIn) -> dict:
    with db.transaction():
        draft = fd.require_draft(db, data.draft_id, data.rev)
        units = db.snapshot(draft.id).units
        ids, flags = set(data.unit_ids), set(data.flags)
        if ids - units.keys():
            raise FundError("Объекта нет в черновике.")
        active, single = _selections(db)
        _check(flags, active, single)
        replace = {single[f] for f in flags if f in single}
        add: list[tuple[int, int]] = []
        for uid in ids:
            have = set(units[uid].flags)
            if data.remove:
                drop = have & flags
            else:
                drop = {f for f in have - flags if single.get(f) in replace}
                add.extend((uid, f) for f in flags - have)
            if drop:
                db.remove_flags(draft.id, uid, drop)
        db.add_flags(draft.id, add)
        fd.bump(draft)
        db.audit(principal, "stays_fund_version", f"fund_draft:{draft.id}", data.model_dump())
        return {"rev": draft.rev}
