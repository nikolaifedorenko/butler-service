"""Запросы к определениям полей и VIP-кодам. Фиксацией управляет вызывающий сценарий."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dictionary import upsert_row
from app.modules.fund.application.fund import FundError, as_dict
from app.modules.fund.application.locking import lock_module

from ..ports.dictionaries import Field, Vip
from .orm import CustomField, Guest, VipCode


class SqlGuestDictionaries:
    def __init__(self, db: Session) -> None:
        self.db = db

    def field_id(self, target: str, code: str) -> int | None:
        return self.db.scalar(select(CustomField.id).where(CustomField.target == target, CustomField.code == code))

    def field(self, fid: int) -> Field | None:
        return self.db.get(CustomField, fid)

    def fields(self) -> list[Field]:
        return list(self.db.scalars(select(CustomField).order_by(CustomField.target, CustomField.sort_order)))

    def save_field(self, fid: int | None, data: dict, columns: tuple[str, ...]) -> tuple[Field, dict]:
        return upsert_row(self.db, CustomField, fid, data, columns, as_dict, FundError("Поле не найдено"))

    def delete_field(self, row: Field) -> None:
        self.db.delete(row)

    def lock(self) -> None:
        lock_module(self.db)

    def code_id(self, code: str) -> int | None:
        return self.db.scalar(select(VipCode.id).where(VipCode.code == code))

    def code(self, code_id: int) -> Vip[Decimal] | None:
        return self.db.get(VipCode, code_id)

    def codes(self) -> list[Vip[Decimal]]:
        return list(self.db.scalars(select(VipCode).order_by(VipCode.sort_order, VipCode.code)))

    def code_texts(self) -> dict[int, tuple[str, bool]]:
        """Один запрос для подбора, включая уже архивированные коды."""
        stmt = select(VipCode.id, VipCode.code, VipCode.archived)
        return {i: (code, bool(arch)) for i, code, arch in self.db.execute(stmt)}

    def new_code(self) -> Vip[Decimal]:
        row = VipCode(archived=False)
        self.db.add(row)
        return row

    def used_by_guest(self, code_id: int) -> bool:
        return self.db.scalar(select(Guest.id).where(Guest.vip_code_id == code_id).limit(1)) is not None

    def delete_code(self, row: Vip[Decimal]) -> None:
        self.db.delete(row)

    def flush(self) -> None:
        self.db.flush()
