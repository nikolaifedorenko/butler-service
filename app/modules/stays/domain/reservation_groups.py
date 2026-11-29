"""Выбор группы совместного проживания по списку броней."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .reservation_status import OCCUPYING


@dataclass(frozen=True, slots=True)
class GroupCandidate:
    reservation_id: int
    status: str
    category_id: int
    group_id: int | None


@dataclass(frozen=True, slots=True)
class JoinGroupPlan:
    group_id: int | None     # None — создать новую группу
    reservation_ids: tuple[int, ...]


class JoinGroupRuleError(ValueError):
    """Выбранные брони нельзя объединить."""


def plan_join(bookings: Sequence[GroupCandidate | None]) -> JoinGroupPlan:
    """Первая существующая группа принимает остальных.

    На входе одна запись на каждый уникальный ID в порядке запроса.
    None обозначает бронь, которая не нашлась.
    """
    found = [booking for booking in bookings if booking is not None]
    if len(bookings) < 2 or len(found) != len(bookings):
        raise JoinGroupRuleError("Укажите хотя бы две брони")
    if any(booking.status not in OCCUPYING for booking in found):
        raise JoinGroupRuleError("Отменённую бронь и «не заехал» в группу не включить")
    if len({booking.category_id for booking in found}) > 1:
        raise JoinGroupRuleError("Совместное проживание — брони одной категории")
    target = next((booking.group_id for booking in found if booking.group_id is not None), None)
    return JoinGroupPlan(target, tuple(booking.reservation_id for booking in found
                                      if target is None or booking.group_id != target))
