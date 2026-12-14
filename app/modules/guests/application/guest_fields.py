"""Настраиваемые поля гостя и брони (§3.1): определения. Значения хранят профиль и бронь."""
from __future__ import annotations

from decimal import Decimal

from app.modules.fund.application.fund import FundConflict, FundError, as_dict

from ..ports.dictionaries import Field, GuestDictionaries

FIELD_KINDS = {"text", "choice", "bool", "date"}
FIELD_TARGETS = {"guest", "reservation"}
FIELD_FIELDS = ("id", "target", "code", "title", "kind", "searchable", "sort_order")


def field_dict(f: Field) -> dict:
    return {**as_dict(f, FIELD_FIELDS), "choices": f.choices}


def save_field(store: GuestDictionaries[Decimal], data: dict, fid: int | None) -> tuple[Field, dict]:
    if data["target"] not in FIELD_TARGETS:
        raise FundError("Поле относится к гостю или к брони")
    if data["kind"] not in FIELD_KINDS:
        raise FundError("Неизвестный тип поля")
    choices = [c.strip() for c in data.get("choices") or [] if c.strip()]
    if data["kind"] == "choice" and not choices:
        raise FundError("Для списка нужны варианты")
    code = data["code"].strip().lower()
    taken = store.field_id(data["target"], code)
    if taken is not None and taken != fid:
        raise FundConflict("Поле с таким кодом уже есть")
    row, before = store.save_field(fid, {**data, "code": code}, FIELD_FIELDS)
    if fid is not None:
        before = {**before, "choices": row.choices}
    row.choices = choices
    return row, before


def delete_field(store: GuestDictionaries[Decimal], fid: int) -> dict:
    row = store.field(fid)
    if row is None:
        raise FundError("Поле не найдено")
    before = field_dict(row)
    store.delete_field(row)
    return before
