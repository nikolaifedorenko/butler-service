"""Модели ответов guests, которые нужны и другим модулям: карточка гостя и его пожелания (их отдаёт
и правка в stays, и чтение в board)."""
from __future__ import annotations

import datetime as dt
from typing import Any

from app.core.external import ExternalRef
from app.core.schemas import ApiModel

JsonDict = dict[str, Any]


class GuestLinkRowOut(ApiModel):
    """Связь гостя в его карточке."""

    id: int
    guest_id: int
    kind: str
    former: bool
    marriage_start: dt.date | None
    marriage_end: dt.date | None
    label: str
    name: str
    special: bool
    vip_code: str


class GuestVipCodeOut(ApiModel):
    id: int
    code: str
    title: str
    archived: bool


class SpecialDateOut(ApiModel):
    date: str
    what: str


class GuestCardOut(ApiModel):
    id: int
    revision: str
    last_name: str
    first_name: str
    middle_name: str
    phone: str
    phone_display: str
    email: str
    birth_date: str | None
    gender: str
    special: bool
    vip_code_id: int | None
    vip_code: GuestVipCodeOut | None
    main_current: int                      # брони, куда дойдёт смена кода
    note: str
    external: ExternalRef | None
    preferences: dict[str, str]
    special_dates: list[SpecialDateOut]
    fields: JsonDict
    links: list[GuestLinkRowOut]


class GuestPrefOut(ApiModel):
    kind: str
    ref_id: int
    priority: int
    title: str
