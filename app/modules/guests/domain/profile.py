"""Состав переданных полей и нормализация контактов профиля."""

import datetime as dt
import re
from typing import Literal, TypedDict

type FieldValue = str | int | float | bool | None | list[FieldValue] | dict[str, FieldValue]

PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")


class SpecialDateValue(TypedDict):
    date: str
    what: str


class GuestProfilePatch(TypedDict, total=False):
    last_name: str
    first_name: str
    middle_name: str
    phone: str
    email: str
    birth_date: dt.date | None
    gender: Literal["m", "f", ""]
    special: bool
    vip_code_id: int | None
    preferences: dict[str, str]
    special_dates: list[SpecialDateValue]
    fields: dict[str, FieldValue]
    note: str


class InvalidPhone(ValueError):
    pass


def normalize_phone(raw: str) -> str:
    """Пустая строка очищает телефон, остальные номера приводятся к E.164."""
    value = raw.strip()
    if not value:
        return ""
    digits = re.sub(r"\D", "", value)
    if digits.startswith("00"):
        digits = digits[2:]
    if not value.startswith("+"):
        if len(digits) == 11 and digits.startswith("8"):
            digits = "7" + digits[1:]
        elif len(digits) == 10:
            digits = "7" + digits
    normalized = "+" + digits
    if not PHONE_RE.fullmatch(normalized):
        raise InvalidPhone("Телефон должен быть в формате +7 999 123-45-67")
    return normalized
