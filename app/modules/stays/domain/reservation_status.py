"""Переходы статусов брони и состав проживающих при позднем заезде."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass

from .reservation_document import StayOccupancy, occupancy_error

STATUS_TITLES = {"tentative": "предварительная", "confirmed": "подтверждена", "in_house": "заселён",
                 "checked_out": "выехал", "cancelled": "отменена", "no_show": "не заехал"}
# Статусы, в которых бронь занимает объект (§4.7).
OCCUPYING = ("tentative", "confirmed", "in_house", "checked_out")
_TRANSITIONS = {
    "tentative": {"confirmed", "cancelled", "no_show"},
    "confirmed": {"tentative", "in_house", "cancelled", "no_show"},
    "in_house": {"checked_out", "confirmed"},
    "checked_out": {"in_house"},
    "cancelled": {"confirmed"},
    "no_show": {"confirmed"},
}


class StatusRuleError(ValueError):
    """Недопустимый переход или дата позднего заезда."""


def check_transition(current: str, target: str, *, check_in: dt.date, today: dt.date) -> bool:
    """Проверить переход. True требует новой даты заезда после «не заехал»."""
    if target not in STATUS_TITLES:
        raise StatusRuleError("Неизвестный статус")
    if target not in _TRANSITIONS[current]:
        raise StatusRuleError(f"Нельзя перевести бронь из «{STATUS_TITLES[current]}» в «{STATUS_TITLES[target]}»")
    if target == "no_show" and today < check_in:
        raise StatusRuleError("Отметить «не заехал» можно с даты заезда")
    return current == "no_show" and target == "confirmed"


def late_arrival_date(original: dt.date, requested: dt.date | None) -> dt.date:
    if requested is None:
        raise StatusRuleError("Укажите новую дату заезда")
    if requested < original:
        raise StatusRuleError("Новая дата заезда — не раньше прежней")
    return requested


@dataclass(frozen=True, slots=True)
class ArrivalRoster:
    check_in: dt.date
    remove_ids: tuple[int, ...]
    move_ids: tuple[int, ...]  # начало этих строк сдвигается на check_in


def plan_arrival_roster(check_in: dt.date, check_out: dt.date, rows: Mapping[int, StayOccupancy]) -> ArrivalRoster:
    """Подготовить правки, сохранив идентификаторы строк с оставшимися ночами."""
    remove_ids: list[int] = []
    move_ids: list[int] = []
    kept: list[StayOccupancy] = []
    for row_id, row in rows.items():
        if row["date_to"] <= check_in:
            remove_ids.append(row_id)
            continue
        if row["date_from"] < check_in:
            move_ids.append(row_id)
            row = {**row, "date_from": check_in}
        kept.append(row)
    if error := occupancy_error(check_in, check_out, kept):
        raise StatusRuleError(error)
    return ArrivalRoster(check_in, tuple(remove_ids), tuple(move_ids))
