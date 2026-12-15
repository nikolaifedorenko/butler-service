"""Смены, ревизии и аудит в сессии запроса."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from contextlib import AbstractContextManager

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction

from ..domain.settings.types import Settings
from ..domain.types.entities import Period
from .orm import ShiftRevision, ShiftType
from .sql_screens import day_code_rows
from .sql_settings import SqlSettingsAdapter


class SqlShiftDictionary:
    def __init__(self, db: Session) -> None:
        self.db = db

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def settings(self, period: Period) -> Settings:
        return SqlSettingsAdapter(self.db).load(period)

    def codes(self) -> dict[str, dict]:
        return day_code_rows(self.db)

    def shifts(self, include_archived: bool) -> Sequence[ShiftType]:
        stmt = select(ShiftType).order_by(ShiftType.sort_order, ShiftType.id)
        if not include_archived:
            stmt = stmt.where(ShiftType.active.is_(True))
        return self.db.scalars(stmt).all()

    def counts(self, ids: list[int]) -> dict[int, int]:
        key = ShiftRevision.shift_type_id
        rows = self.db.execute(select(key, func.count(ShiftRevision.id)).where(key.in_(ids)).group_by(key))
        return {type_id: count for type_id, count in rows}

    def find(self, type_id: int) -> ShiftType | None:
        return self.db.get(ShiftType, type_id)

    def by_code(self, code: str) -> ShiftType | None:
        return self.db.scalar(select(ShiftType).where(ShiftType.code == code))

    def has_other_default(self, type_id: int) -> bool:
        return self.db.scalar(select(ShiftType.id).where(ShiftType.is_default_off.is_(True),
                                                        ShiftType.id != type_id)) is not None

    def create(self, values: dict[str, object]) -> ShiftType:
        row = ShiftType(**values)
        self.db.add(row)
        return row

    def history(self, type_id: int) -> Sequence[ShiftRevision]:
        return self.db.scalars(select(ShiftRevision).where(
            ShiftRevision.shift_type_id == type_id).order_by(ShiftRevision.valid_from)).all()

    def has_revisions(self, type_id: int) -> bool:
        return self.db.scalar(select(ShiftRevision.id).where(ShiftRevision.shift_type_id == type_id)
                              .limit(1)) is not None

    def add_revision(self, type_id: int, valid_from: dt.date, values: dict[str, object]) -> ShiftRevision:
        row = ShiftRevision(shift_type_id=type_id, valid_from=valid_from, **values)
        self.db.add(row)
        return row

    def flush(self) -> None:
        self.db.flush()

    def audit(self, principal: Principal, action: str, target: str, data: dict | None = None) -> None:
        audit(self.db, principal, action, target, data)
