"""SQL-чтение версий фонда. Все снимки диапазона загружаются пакетно."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.identity import User

from ..domain.snapshots import CategoryInfo, FundSnapshot, GroupInfo, UnitInfo
from ..ports.read import Flag, FlagGroup, Kind, Version
from .orm import (
    Category,
    CategoryKind,
    CategoryState,
    FundVersion,
    GroupState,
    Unit,
    UnitFlag,
    UnitFlagGroup,
    UnitLineage,
    UnitState,
    UnitStateFlag,
)


def _group_paths(rows: list[GroupState]) -> dict[int, GroupInfo]:
    by_id = {r.group_id: r for r in rows}

    def path(gid: int) -> tuple[int, ...]:
        chain: list[int] = []
        seen: set[int] = set()
        cur: int | None = gid
        while cur is not None and cur in by_id and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            cur = by_id[cur].parent_id
        return tuple(reversed(chain))

    return {r.group_id: GroupInfo(id=r.group_id, parent_id=r.parent_id, title=r.title,
                                  sort_order=r.sort_order, path=path(r.group_id),
                                  escorted=bool(r.escorted)) for r in rows}


def _category_info(r: CategoryState, kind_title: str | None) -> CategoryInfo:
    return CategoryInfo(id=r.category_id, code=r.code, title=r.title, kind_id=r.kind_id, weight=float(r.weight),
                        escorted=bool(r.escorted), sort_order=r.sort_order, kind_title=kind_title or "")


def _load(db: Session, versions: list[tuple[int, dt.date]],
          cats: dict[int, dict[int, CategoryInfo]] | None = None) -> list[FundSnapshot]:
    """Снимки перечисленных версий: по одному запросу на тип состояния (IN по всем версиям);
    флаги объектов — в том же запросе, что и объекты. cats — уже прочитанные категории."""
    ids = [v for v, _ in versions]
    if cats is None:
        cats = defaultdict(dict)
        for cat, kind in db.execute(select(CategoryState, CategoryKind.title)
                                    .outerjoin(CategoryKind, CategoryKind.id == CategoryState.kind_id)
                                    .where(CategoryState.version_id.in_(ids))):
            cats[cat.version_id][cat.category_id] = _category_info(cat, kind)
    group_rows: dict[int, list[GroupState]] = defaultdict(list)
    for grp in db.scalars(select(GroupState).where(GroupState.version_id.in_(ids))):
        group_rows[grp.version_id].append(grp)
    unit_rows: dict[tuple[int, int], UnitState] = {}
    flags: dict[tuple[int, int], set[int]] = defaultdict(set)
    for unit, fid in db.execute(
            select(UnitState, UnitStateFlag.flag_id)
            .outerjoin(UnitStateFlag, and_(UnitStateFlag.version_id == UnitState.version_id,
                                           UnitStateFlag.unit_id == UnitState.unit_id))
            .where(UnitState.version_id.in_(ids))):
        unit_rows[(unit.version_id, unit.unit_id)] = unit
        if fid is not None:
            flags[(unit.version_id, unit.unit_id)].add(fid)
    units: dict[int, dict[int, UnitInfo]] = defaultdict(dict)
    for (vid, uid), unit in unit_rows.items():
        units[vid][uid] = UnitInfo(id=uid, label=unit.label, category_id=unit.category_id, group_id=unit.group_id,
                                   area=unit.area, bedrooms=unit.bedrooms, capacity=unit.capacity,
                                   linked_unit_id=unit.linked_unit_id, floor=unit.floor,
                                   flags=frozenset(flags.get((vid, uid), ())))
    return [FundSnapshot(version_id=vid, valid_from=d, categories=cats.get(vid, {}),
                         groups=_group_paths(group_rows[vid]), units=units[vid])
            for vid, d in versions]


def _version(row: FundVersion) -> Version:
    return Version(row.id, row.valid_from, row.status, row.rev, row.base_version_id, row.note, row.published_at)


class SqlFundReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def boundaries(self, window: tuple[dt.date, dt.date] | None) -> list[dt.date]:
        stmt = select(FundVersion.valid_from).where(FundVersion.status == "published")
        if window is not None:
            stmt = stmt.where(FundVersion.valid_from.between(*window))
        return list(self.db.scalars(stmt))

    def published(self, first: dt.date, last: dt.date) -> list[FundSnapshot]:
        """Опубликованные версии, действующие в [first, last]: та, что на first, и начатые позже.
        Запросов 3: версии с категориями (внешнее соединение) + узлы + объекты с флагами —
        фонд читают все виды, и бюджет SQL шахматки и табло дня (≤ 30) это учитывает."""
        published = FundVersion.status == "published"
        on_first = select(func.max(FundVersion.valid_from)).where(published, FundVersion.valid_from <= first)
        rows = self.db.execute(
            select(FundVersion.id, FundVersion.valid_from, CategoryState, CategoryKind.title)
            .outerjoin(CategoryState, CategoryState.version_id == FundVersion.id)
            .outerjoin(CategoryKind, CategoryKind.id == CategoryState.kind_id)
            .where(published, FundVersion.valid_from <= last,
                   FundVersion.valid_from >= func.coalesce(on_first.scalar_subquery(), dt.date.min))
            .order_by(FundVersion.valid_from)).all()
        if not rows:
            return []
        versions = list(dict.fromkeys((vid, d) for vid, d, _c, _k in rows))
        cats: dict[int, dict[int, CategoryInfo]] = defaultdict(dict)
        for vid, _d, c, kind in rows:
            if c is not None:
                cats[vid][c.category_id] = _category_info(c, kind)
        return _load(self.db, versions, cats)

    def snapshot(self, version_id: int) -> FundSnapshot:
        """Снимок любой версии, включая черновик."""
        d = self.db.scalar(select(FundVersion.valid_from).where(FundVersion.id == version_id))
        if d is None:
            raise LookupError(f"версия фонда {version_id} не найдена")
        return _load(self.db, [(version_id, d)])[0]

    def category_exists(self, category_id: int) -> bool:
        """Категория постоянна по id: проверка существования, а не наличия в версии."""
        return self.db.get(Category, category_id) is not None

    def unit_exists(self, unit_id: int) -> bool:
        """Объект постоянен по id: проверка существования, а не наличия в версии."""
        return self.db.get(Unit, unit_id) is not None

    def version(self, version_id: int) -> Version | None:
        row = self.db.get(FundVersion, version_id)
        return _version(row) if row is not None else None

    def versions(self) -> list[tuple[Version, str | None]]:
        rows = self.db.execute(select(FundVersion, User.username)
                               .outerjoin(User, User.id == FundVersion.author_id)
                               .order_by(FundVersion.valid_from, FundVersion.id))
        return [(_version(row), username) for row, username in rows]

    def draft(self) -> Version | None:
        row = self.db.scalar(select(FundVersion).where(FundVersion.status == "draft"))
        return _version(row) if row is not None else None

    def flag_groups(self) -> list[FlagGroup]:
        stmt = select(UnitFlagGroup).order_by(UnitFlagGroup.sort_order, UnitFlagGroup.id)
        return [FlagGroup(g.id, g.title, g.multiple, g.required, g.show, g.symbol, g.color, g.sort_order)
                for g in self.db.scalars(stmt)]

    def flags(self) -> list[Flag]:
        return list(self.db.scalars(select(UnitFlag).order_by(UnitFlag.sort_order, UnitFlag.id)))

    def kinds(self) -> list[Kind]:
        rows = self.db.scalars(select(CategoryKind).order_by(CategoryKind.sort_order, CategoryKind.id))
        return [Kind(k.id, k.title, k.sort_order, k.expanded, k.archived) for k in rows]

    def predecessors(self, version_id: int) -> list[tuple[int, int]]:
        rows = self.db.execute(select(UnitLineage.unit_id, UnitLineage.predecessor_id)
                               .where(UnitLineage.version_id == version_id))
        return [(key, pred) for key, pred in rows]
