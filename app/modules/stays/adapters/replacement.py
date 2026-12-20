"""Операции replacement в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.modules.fund.models import (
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
from app.modules.fund.ports.drafts import KindRow
from app.modules.guests.models import CustomField, Guest, GuestLink, GuestPref, VipCode
from app.modules.guests.ports.profiles import Guest as Profile

from ..ports import replacement as records
from .orm import (
    Assignment,
    Block,
    BlockNight,
    Companion,
    CoverageGuest,
    CoverageLine,
    Escort,
    Label,
    Logistics,
    Move,
    Occupant,
    Ooo,
    Reservation,
    ReservationEditLease,
    StayGroup,
    StaysSettings,
)

# Таблицы stays_*, fund_* и guests*: каждая — либо данные шахматки (удаляются, в порядке внешних ключей: сначала
# ссылающиеся), либо настройки модуля (остаются). Тест сверяет списки со всей схемой модуля.
# модели разных таблиц: общего типа с id и __table__ у них нет — Any
WIPE: tuple[Any, ...] = (
    CoverageGuest,
    CoverageLine,
    Occupant,
    Companion,
    Logistics,
    Move,
    Assignment,
    Reservation,
    StayGroup,
    GuestLink,
    GuestPref,
    Guest,
    BlockNight,
    Block,
    Ooo,
    UnitLineage,
    UnitStateFlag,
    UnitState,
    GroupState,
    CategoryState,
    FundVersion,
    UnitFlag,
    Unit,
    Category,
    FundGroup,
)
KEEP = (StaysSettings, Label, CustomField, Escort, CategoryKind, UnitFlagGroup, VipCode)
# Временные права вкладок удаляются каскадом с бронями. Их токены не входят
# в копию Excel, а продление права не отменяет предпросмотр замены фонда.
DELETE_WITH_BOOKINGS = (ReservationEditLease,)

# Счётчики удаляемых записей для предпросмотра и результата замены.
COUNTED: dict[str, Any] = {
    "units": Unit,
    "categories": Category,
    "groups": FundGroup,
    "flags": UnitFlag,
    "versions": FundVersion,
    "reservations": Reservation,
    "guests": Guest,
    "coverage": CoverageLine,
    "ooo": Ooo,
    "blocks": Block,
}
# Сущности, чьи ID пишутся в файл фонда. SQLite (без AUTOINCREMENT) после удаления всех строк
# начал бы id заново с 1, и старый файл, загруженный потом черновиком, совпал бы ID с чужими
# объектами. Заглушка с прежним наибольшим id на время загрузки — новые id идут после старых.
_FILE_IDS = (Unit, Category, FundGroup, UnitFlag)
_PLACEHOLDER = "\u2063начальная загрузка"


def _latest(db: Session, col, key, value) -> dict:
    """id → значение из последней (по дате) опубликованной версии, где оно есть."""
    out: dict = {}
    rows = db.execute(
        select(key, value)
        .join(FundVersion, FundVersion.id == col)
        .where(FundVersion.status == "published")
        .order_by(FundVersion.valid_from)
    )
    for k, v in rows:
        out[k] = v
    return out


def raw_sheet_names() -> dict[str, str]:
    """Таблица → имя листа сырой копии: имя таблицы, не длиннее 31 символа (предел Excel), без повторов."""
    out: dict[str, str] = {}
    for m in WIPE:
        name, n = m.__tablename__[:31], 1
        while name in out.values():
            n += 1
            name = f"{m.__tablename__[: 31 - len(str(n)) - 1]}~{n}"
        out[m.__tablename__] = name
    return out


class SqlReplacement:
    def __init__(self, db: Session) -> None:
        self.db = db

    def kinds(self) -> list[KindRow]:
        return list(self.db.scalars(select(CategoryKind)))

    def counts(self) -> dict[str, int]:
        return {k: int(self.db.scalar(select(func.count()).select_from(m)) or 0) for k, m in COUNTED.items()}

    def fingerprint_rows(self) -> Iterable[list]:
        for model in (*WIPE, CategoryKind, UnitFlagGroup):
            table = model.__table__
            yield [table.name, list(table.columns.keys())]
            rows = select(*table.columns).order_by(*table.primary_key.columns)
            for row in self.db.execute(rows.execution_options(yield_per=1000)):
                yield list(row)

    def raw_tables(self) -> Iterable[tuple[str, list[str], Iterable[Sequence[object]]]]:
        names = raw_sheet_names()
        for model in WIPE:
            table = model.__table__
            rows = select(*table.columns).order_by(*table.primary_key.columns)
            yield names[table.name], list(table.columns.keys()), self.db.execute(rows)

    def codes(self) -> dict:
        return _latest(self.db, CategoryState.version_id, CategoryState.category_id, CategoryState.code)

    def units(self) -> dict:
        return _latest(self.db, UnitState.version_id, UnitState.unit_id, UnitState.label)

    def labels(self) -> dict:
        return dict(self.db.execute(select(Label.id, Label.title)).all())

    def profiles(self) -> dict[int, Profile]:
        return {g.id: g for g in self.db.scalars(select(Guest).order_by(Guest.id))}

    def assignments(self) -> Iterable[tuple[int, int | None]]:
        return (
            (rid, uid)
            for rid, uid in self.db.execute(
                select(Assignment.reservation_id, Assignment.unit_id).order_by(
                    Assignment.reservation_id, Assignment.seg_index
                )
            )
        )

    def occupants(self) -> Iterable[tuple[int, int, str]]:
        return (
            (rid, gid, role)
            for rid, gid, role in self.db.execute(
                select(Occupant.reservation_id, Occupant.guest_id, Occupant.role).order_by(
                    Occupant.reservation_id, Occupant.id
                )
            )
        )

    def bookings(self) -> Iterable[records.Booking]:
        return self.db.scalars(select(Reservation).order_by(Reservation.check_in, Reservation.id))

    def wipe(self) -> None:
        """Удаляет данные шахматки (WIPE) в порядке внешних ключей; KEEP не трогает."""
        self.db.execute(update(GroupState).values(parent_id=None))  # ссылки внутри таблицы
        self.db.execute(update(FundVersion).values(base_version_id=None))
        for model in WIPE:
            self.db.execute(delete(model))
        self.db.flush()
        self.db.expire_all()

    def maxima(self) -> dict:
        return {m: self.db.scalar(select(func.max(m.id))) for m in _FILE_IDS}

    def hold(self, maxima: dict) -> list:
        rows = [m(id=n, title=_PLACEHOLDER) if m is UnitFlag else m(id=n) for m, n in maxima.items() if n]
        self.db.add_all(rows)
        self.db.flush()
        return rows

    def release(self, rows: list) -> None:
        for r in rows:
            self.db.delete(r)
        self.db.flush()

    def publish(self, day: dt.date, author_id: int | None, now: dt.datetime) -> None:
        self.db.add(
            FundVersion(
                valid_from=day,
                status="published",
                rev=1,
                note="Начальная загрузка",
                author_id=author_id,
                created_at=now,
                published_at=now,
            )
        )
        self.db.flush()
