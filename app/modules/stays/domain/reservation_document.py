"""Входной документ брони и правила дат, состава и категории."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Required, TypedDict


class MoveWrite(TypedDict):
    move_date: dt.date
    category_id: int


class StayOccupancy(TypedDict):
    date_from: dt.date
    date_to: dt.date
    role: str


class OccupantWrite(StayOccupancy, total=False):
    guest_id: Required[int]
    id: int | None  # без id создаётся новая строка проживания


class CompanionWrite(TypedDict):
    kind: str
    description: str


class LogisticsWrite(TypedDict, total=False):
    kind: Required[str]
    date: dt.date | None
    time: str
    description: str


class ReservationChildren(TypedDict):
    moves: list[MoveWrite]
    occupants: list[OccupantWrite]
    companions: list[CompanionWrite]
    logistics: list[LogisticsWrite]


class ReservationDocument(ReservationChildren, total=False):
    """Типы полей формы и внутренних операций до проверки правил брони.

    Отсутствующие скалярные поля сохраняются при правке, кроме vip_code_id:
    пропущенный VIP-код обрабатывается как None по правилам выбора кода.
    Коллекции передаются целиком. Пропуск fields заменяет настраиваемые поля пустым набором.
    pins=None оставляет закрепления прежними. None внутри pins снимает закрепление сегмента.
    Версия и токен редактирования проверяются отдельно и в документ не входят.
    """

    check_in: Required[dt.date]
    check_out: Required[dt.date]
    category_id: Required[int]
    number: str
    status: str  # учитывается только при создании
    early: bool
    late: bool
    paid_category_id: int | None
    label_id: int | None
    customer: str
    note: str
    escort_mode: str
    vip_code_id: int | None
    fields: dict[str, object]
    group_id: int | None
    pins: dict[int, int | None] | None


@dataclass(frozen=True, slots=True)
class GroupSchedule:
    category_id: int
    moves: Sequence[tuple[dt.date, int]]


def normalize_schedule(doc: ReservationDocument, group: GroupSchedule | None) -> ReservationDocument:
    """Новичок наследует категорию и переезды группы. Оплата своей категории хранится как NULL."""
    if doc.get("paid_category_id") == doc["category_id"]:
        doc = {**doc, "paid_category_id": None}
    if group is not None:
        doc = {**doc, "category_id": group.category_id,
               "moves": [{"move_date": day, "category_id": category} for day, category in group.moves]}
        if doc.get("paid_category_id") == group.category_id:
            doc["paid_category_id"] = None
    return doc


def valid_group_moves(check_in: dt.date, check_out: dt.date, moves: Sequence[MoveWrite]) -> bool:
    return all(check_in < move["move_date"] < check_out for move in moves)


def occupancy_error(check_in: dt.date, check_out: dt.date, occupants: Sequence[StayOccupancy]) -> str | None:
    for occupant in occupants:
        if not (check_in <= occupant["date_from"] < occupant["date_to"] <= check_out):
            return "Даты гостя вне дат брони"
        if occupant["role"] not in ("main", "guest"):
            return "Роль гостя: главный или проживающий"
    if not occupants:
        return None  # внешний источник может прислать бронь без состава
    night = check_in
    while night < check_out:
        count = sum(o["role"] == "main" and o["date_from"] <= night < o["date_to"] for o in occupants)
        if count != 1:
            reason = "нет главного гостя" if not count else "два главных гостя"
            return f"На {night:%d.%m} {reason}"
        night += dt.timedelta(days=1)
    return None
