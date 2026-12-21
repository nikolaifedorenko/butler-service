"""Запись фонда в PostgreSQL в сессии вызывающей операции."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager
from typing import Any

from sqlalchemy import delete, func, insert, literal, select, text, update
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction

from ..domain.snapshots import FundSnapshot, group_depth
from ..ports.drafts import (
    STATE_FIELDS,
    CategoryRow,
    FlagGroupRow,
    FlagRow,
    GroupRow,
    KindRow,
    MutableFund,
    SeriesRow,
    UnitRow,
    VersionRow,
)
from .orm import (
    Category,
    CategoryKind,
    CategoryState,
    FundGroup,
    FundVersion,
    GroupState,
    Unit,
    UnitFlag,
    UnitFlagGroup,
    UnitLineage,
    UnitState,
    UnitStateFlag,
)
from .read import SqlFundReader

_LOCK_KEY = 0x53544159  # «STAY» — один замок для фонда и броней до конца транзакции.

_STATE: dict[str, tuple[Any, str, tuple[str, ...]]] = {
    "category": (CategoryState, "category_id", STATE_FIELDS["category"]),
    "group": (GroupState, "group_id", STATE_FIELDS["group"]),
    "unit": (UnitState, "unit_id", STATE_FIELDS["unit"]),
}


class SqlDraftStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _add(self, row: Category | FundGroup | Unit) -> int:
        self.db.add(row)
        self.db.flush()
        return row.id

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def lock(self) -> None:
        self.db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})

    def flush(self) -> None:
        self.db.flush()

    def snapshot(self, version_id: int) -> FundSnapshot:
        return SqlFundReader(self.db).snapshot(version_id)

    def current_draft(self) -> VersionRow | None:
        return self.db.scalar(select(FundVersion).where(FundVersion.status == "draft"))

    def published_on(self, day: dt.date) -> VersionRow | None:
        return self.db.scalar(
            select(FundVersion).where(FundVersion.status == "published", FundVersion.valid_from == day)
        )

    def copy_states(self, src: int, dst: int) -> None:
        """Полная копия снимка версии src в версию dst (порядок учитывает составные FK)."""
        for model, cols in (
            (CategoryState, ("category_id", "code", "title", "kind_id", "weight", "escorted", "sort_order")),
            (GroupState, ("group_id", "parent_id", "title", "sort_order", "escorted")),
            (UnitState, ("unit_id", *STATE_FIELDS["unit"])),
            (UnitStateFlag, ("unit_id", "flag_id")),
        ):
            sel = select(literal(dst), *(getattr(model, c) for c in cols)).where(model.version_id == src)
            self.db.execute(insert(model).from_select(["version_id", *cols], sel))

    def drop_states(self, version_id: int) -> None:
        for model in (UnitStateFlag, UnitState, GroupState, CategoryState):
            self.db.execute(delete(model).where(model.version_id == version_id))

    def latest(self, valid_from: dt.date) -> VersionRow | None:
        return self.db.scalar(
            select(FundVersion)
            .where(FundVersion.status == "published", FundVersion.valid_from <= valid_from)
            .order_by(FundVersion.valid_from.desc())
            .limit(1)
        )

    def earliest(self) -> VersionRow | None:
        return self.db.scalar(
            select(FundVersion).where(FundVersion.status == "published").order_by(FundVersion.valid_from).limit(1)
        )

    def new_draft(self, valid_from: dt.date, base_id: int, author_id: int | None, note: str) -> VersionRow:
        draft = FundVersion(
            valid_from=valid_from, status="draft", base_version_id=base_id, rev=1, author_id=author_id, note=note
        )
        self.db.add(draft)
        self.db.flush()
        return draft

    def refresh_draft(self, draft_id: int) -> VersionRow | None:
        return self.db.scalar(
            select(FundVersion)
            .where(FundVersion.id == draft_id, FundVersion.status == "draft")
            .execution_options(populate_existing=True)
        )

    def latest_id(self, valid_from: dt.date) -> int | None:
        return self.db.scalar(
            select(FundVersion.id)
            .where(FundVersion.status == "published", FundVersion.valid_from <= valid_from)
            .order_by(FundVersion.valid_from.desc())
            .limit(1)
        )

    def category(self, vid: int, category_id: int) -> CategoryRow | None:
        return self.db.get(CategoryState, (vid, category_id))

    def new_category_id(self) -> int:
        return self._add(Category())

    def new_category(self, vid: int, category_id: int) -> CategoryRow:
        row = CategoryState(version_id=vid, category_id=category_id)
        self.db.add(row)
        return row

    def has_category_units(self, vid: int, category_id: int) -> bool:
        return bool(
            self.db.scalar(
                select(func.count())
                .select_from(UnitState)
                .where(UnitState.version_id == vid, UnitState.category_id == category_id)
            )
        )

    def remove_category(self, vid: int, category_id: int) -> None:
        self.db.execute(
            delete(CategoryState).where(CategoryState.version_id == vid, CategoryState.category_id == category_id)
        )

    def group(self, vid: int, group_id: int) -> GroupRow | None:
        return self.db.get(GroupState, (vid, group_id))

    def new_group_id(self) -> int:
        return self._add(FundGroup())

    def new_group(self, vid: int, group_id: int) -> GroupRow:
        row = GroupState(version_id=vid, group_id=group_id)
        self.db.add(row)
        return row

    def has_group_units(self, vid: int, group_id: int) -> bool:
        return bool(
            self.db.scalar(
                select(func.count())
                .select_from(UnitState)
                .where(UnitState.version_id == vid, UnitState.group_id == group_id)
            )
        )

    def remove_group(self, vid: int, group_id: int) -> None:
        self.db.execute(delete(GroupState).where(GroupState.version_id == vid, GroupState.group_id == group_id))

    def unit(self, vid: int, unit_id: int) -> UnitRow | None:
        return self.db.get(UnitState, (vid, unit_id))

    def create_series(self, vid: int, rows: list[SeriesRow]) -> list[int]:
        units = [Unit() for _ in rows]
        self.db.add_all(units)
        self.db.flush()
        self.db.add_all(
            UnitState(version_id=vid, unit_id=u.id, label=r.label, category_id=r.category_id, group_id=r.group_id,
                      floor=r.floor, area=r.area, bedrooms=r.bedrooms, capacity=r.capacity)
            for u, r in zip(units, rows, strict=True)
        )
        self.db.flush()
        self.add_flags(vid, ((u.id, f) for u, r in zip(units, rows, strict=True) for f in r.flags))
        self.db.flush()
        return [u.id for u in units]

    def new_unit_id(self) -> int:
        return self._add(Unit())

    def add_unit(self, vid: int, uid: int, label: str, category_id: int, group_id: int | None, floor: str) -> None:
        self.db.add(
            UnitState(
                version_id=vid, unit_id=uid, label=label, category_id=category_id, group_id=group_id, floor=floor
            )
        )

    def assign_category(self, vid: int, ids: set[int], category_id: int) -> None:
        self.db.execute(
            update(UnitState).where(UnitState.version_id == vid, UnitState.unit_id.in_(ids))
            .values(category_id=category_id)
        )

    def unit_flags(self, vid: int, unit_id: int) -> set[int]:
        return set(
            self.db.scalars(
                select(UnitStateFlag.flag_id).where(UnitStateFlag.version_id == vid, UnitStateFlag.unit_id == unit_id)
            )
        )

    def known_flags(self, want: set[int]) -> Sequence[FlagRow]:
        return self.db.scalars(select(UnitFlag).where(UnitFlag.id.in_(want))).all()

    def remove_flags(self, vid: int, unit_id: int, flags: set[int]) -> None:
        self.db.execute(
            delete(UnitStateFlag).where(
                UnitStateFlag.version_id == vid, UnitStateFlag.unit_id == unit_id, UnitStateFlag.flag_id.in_(flags)
            )
        )

    def add_flags(self, vid: int, pairs: Iterable[tuple[int, int]]) -> None:
        self.db.add_all(UnitStateFlag(version_id=vid, unit_id=u, flag_id=f) for u, f in pairs)

    def label_owner(self, vid: int, label: str) -> int | None:
        return self.db.scalar(select(UnitState.unit_id).where(UnitState.version_id == vid, UnitState.label == label))

    def remove_unit(self, vid: int, unit_id: int) -> None:
        self.db.execute(
            delete(UnitStateFlag).where(UnitStateFlag.version_id == vid, UnitStateFlag.unit_id == unit_id)
        )
        self.db.execute(delete(UnitState).where(UnitState.version_id == vid, UnitState.unit_id == unit_id))
        self.db.flush()

    def code_owner(self, vid: int, code: str) -> int | None:
        return self.db.scalar(
            select(CategoryState.category_id).where(CategoryState.version_id == vid, CategoryState.code == code)
        )

    def group_owner(self, vid: int, parent_id: int | None, title: str) -> int | None:
        return self.db.scalar(
            select(GroupState.group_id).where(
                GroupState.version_id == vid, GroupState.parent_id == parent_id, GroupState.title == title
            )
        )

    def has_children(self, vid: int, group_id: int) -> bool:
        return bool(
            self.db.scalar(
                select(func.count())
                .select_from(GroupState)
                .where(GroupState.version_id == vid, GroupState.parent_id == group_id)
            )
        )

    def add_lineage(self, vid: int, pairs: Iterable[tuple[int, int]]) -> None:
        self.db.add_all(UnitLineage(unit_id=u, predecessor_id=p, version_id=vid) for u, p in pairs)

    def has_flag(self, vid: int, unit_id: int, flag_id: int) -> bool:
        return self.db.get(UnitStateFlag, (vid, unit_id, flag_id)) is not None

    def load_fund(self, vid: int) -> MutableFund:
        rows = {}
        for kind, (model, key, cols) in _STATE.items():
            rows[kind] = {
                r[0]: dict(zip(cols, r[1:], strict=True))
                for r in self.db.execute(
                    select(getattr(model, key), *(getattr(model, c) for c in cols)).where(model.version_id == vid)
                )
            }
        flags: dict[int, set[int]] = {u: set() for u in rows["unit"]}
        for uid, fid in self.db.execute(
            select(UnitStateFlag.unit_id, UnitStateFlag.flag_id).where(UnitStateFlag.version_id == vid)
        ):
            flags[uid].add(fid)
        return MutableFund(rows, flags)

    def store_fund(self, vid: int, f: MutableFund) -> None:
        """Переписать снимок версии целиком: удаление до вставки снимает конфликты UNIQUE при обмене
        обозначениями, узлы вставляются от корня (FK на родителя в той же версии)."""
        self.drop_states(vid)
        self.db.flush()
        groups = f.rows["group"]
        order = {"group": sorted(groups, key=lambda g: (group_depth(groups, g), g))}
        for kind, (model, key, _cols) in _STATE.items():
            rows = f.rows[kind]
            values = [{"version_id": vid, key: i, **rows[i]} for i in order.get(kind, sorted(rows))]
            if values:
                self.db.execute(insert(model), values)
        pairs = [
            {"version_id": vid, "unit_id": u, "flag_id": fl} for u in sorted(f.flags) for fl in sorted(f.flags[u])
        ]
        if pairs:
            self.db.execute(insert(UnitStateFlag), pairs)
        self.db.flush()

    def later(self, day: dt.date) -> Sequence[VersionRow]:
        return list(
            self.db.scalars(
                select(FundVersion)
                .where(FundVersion.status == "published", FundVersion.valid_from > day)
                .order_by(FundVersion.valid_from)
            )
        )

    def invalidate(self) -> None:
        self.db.expire_all()

    def redirect_links(self, source: int, target: int) -> None:
        self.db.execute(update(UnitLineage).where(UnitLineage.version_id == source).values(version_id=target))
        self.db.execute(
            update(FundVersion).where(FundVersion.base_version_id == source).values(base_version_id=target)
        )

    def delete_version(self, version: VersionRow) -> None:
        self.db.delete(version)

    def refresh_version(self, version_id: int) -> VersionRow | None:
        return self.db.get(FundVersion, version_id, populate_existing=True)

    def first_day(self) -> dt.date | None:
        return self.db.scalar(select(func.min(FundVersion.valid_from)).where(FundVersion.status == "published"))

    def is_base(self, vid: int) -> bool:
        return bool(
            self.db.scalar(
                select(func.count())
                .select_from(FundVersion)
                .where(FundVersion.status == "draft", FundVersion.base_version_id == vid)
            )
        )

    def unlink_version(self, vid: int) -> None:
        self.db.execute(delete(UnitLineage).where(UnitLineage.version_id == vid))
        self.db.execute(update(FundVersion).where(FundVersion.base_version_id == vid).values(base_version_id=None))
        self.db.flush()

    def published_id(self, day: dt.date) -> int | None:
        return self.db.scalar(
            select(FundVersion.id).where(FundVersion.valid_from == day, FundVersion.status == "published")
        )

    def has_units(self, vid: int) -> bool:
        return bool(self.db.scalar(select(func.count()).select_from(UnitState).where(UnitState.version_id == vid)))

    def flag_ids(self) -> dict[str, int]:
        return {t: fid for fid, t in self.db.execute(select(UnitFlag.id, UnitFlag.title))}

    def flag_groups(self) -> Sequence[FlagGroupRow]:
        return self.db.scalars(select(UnitFlagGroup).order_by(UnitFlagGroup.sort_order, UnitFlagGroup.id)).all()

    def new_flag_group(self) -> FlagGroupRow:
        row = UnitFlagGroup()
        self.db.add(row)
        return row

    def delete_flag_group(self, row: FlagGroupRow) -> None:
        self.db.delete(row)

    def flags(self) -> Sequence[FlagRow]:
        return self.db.scalars(select(UnitFlag)).all()

    def kinds(self) -> Sequence[KindRow]:
        return self.db.scalars(select(CategoryKind).order_by(CategoryKind.sort_order, CategoryKind.id)).all()

    def flag_owner(self, title: str) -> int | None:
        return self.db.scalar(select(UnitFlag.id).where(UnitFlag.title == title))

    def flag(self, flag_id: int) -> FlagRow | None:
        return self.db.get(UnitFlag, flag_id)

    def new_flag(self) -> FlagRow:
        row = UnitFlag()
        self.db.add(row)
        return row

    def flag_in_use(self, flag_id: int) -> bool:
        return bool(
            self.db.scalar(select(func.count()).select_from(UnitStateFlag).where(UnitStateFlag.flag_id == flag_id))
        )

    def delete_flag(self, row: FlagRow) -> None:
        self.db.delete(row)

    def kind(self, kind_id: int) -> KindRow | None:
        return self.db.get(CategoryKind, kind_id)

    def new_kind(self) -> KindRow:
        row = CategoryKind(archived=False)
        self.db.add(row)
        return row

    def kind_in_use(self, kind_id: int) -> bool:
        return bool(
            self.db.scalar(select(func.count()).select_from(CategoryState).where(CategoryState.kind_id == kind_id))
        )

    def delete_kind(self, row: KindRow) -> None:
        self.db.delete(row)
