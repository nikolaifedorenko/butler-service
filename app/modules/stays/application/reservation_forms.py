"""Тела запросов к броням и группам совместного проживания."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from ..domain.reservation_document import ReservationDocument


class MoveIn(BaseModel):
    move_date: dt.date
    category_id: int


class OccupantIn(BaseModel):
    id: int | None = None
    guest_id: int
    date_from: dt.date
    date_to: dt.date
    role: Literal["main", "guest"] = "guest"


class CompanionIn(BaseModel):
    kind: str = "other"
    description: str = Field("", max_length=255)


class LogisticsIn(BaseModel):
    kind: str = "transfer"
    date: dt.date | None = None
    time: str = Field("", pattern=r"^(|\d{2}:\d{2})$")
    description: str = Field("", max_length=255)


class ReservationIn(BaseModel):
    number: str = Field("", max_length=40)
    status: Literal["tentative", "confirmed"] = "confirmed"     # только при создании
    check_in: dt.date
    check_out: dt.date
    early: bool = False
    late: bool = False
    category_id: int
    paid_category_id: int | None = None                       # пусто — категория брони
    label_id: int | None = None
    customer: str = Field("", max_length=160)
    note: str = Field("", max_length=4000)
    escort_mode: Literal["rules", "required", "declined"] = "rules"      # ручная отметка главнее правил
    vip_code_id: int | None = None            # пусто при создании — из профиля главного гостя
    fields: dict = {}
    group_id: int | None = None
    moves: list[MoveIn] = []
    occupants: list[OccupantIn] = []
    companions: list[CompanionIn] = []
    logistics: list[LogisticsIn] = []
    pins: dict[int, int | None] | None = None              # сегмент → объект; None — «авто»
    version: int | None = None                                 # обязательна при правке
    edit_token: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")

    def to_document(self) -> ReservationDocument:
        return {
            "number": self.number, "status": self.status, "check_in": self.check_in, "check_out": self.check_out,
            "early": self.early, "late": self.late, "category_id": self.category_id,
            "paid_category_id": self.paid_category_id, "label_id": self.label_id, "customer": self.customer,
            "note": self.note, "escort_mode": self.escort_mode, "vip_code_id": self.vip_code_id,
            "fields": self.fields, "group_id": self.group_id, "pins": self.pins,
            "moves": [{"move_date": m.move_date, "category_id": m.category_id} for m in self.moves],
            "occupants": [{"id": o.id, "guest_id": o.guest_id, "date_from": o.date_from,
                           "date_to": o.date_to, "role": o.role} for o in self.occupants],
            "companions": [{"kind": c.kind, "description": c.description} for c in self.companions],
            "logistics": [{"kind": item.kind, "date": item.date, "time": item.time,
                           "description": item.description} for item in self.logistics],
        }


class EditLeaseIn(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")


class StatusIn(BaseModel):
    status: str
    version: int
    new_check_in: dt.date | None = None


class GroupIn(BaseModel):
    title: str = Field("", max_length=120)


class JoinIn(BaseModel):
    reservation_ids: list[int] = Field(min_length=2, max_length=10)


class LeaveIn(BaseModel):
    reservation_id: int
