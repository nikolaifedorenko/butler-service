"""Закрепление объекта в частях сегмента брони."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass


def pin_target(unit_id: int | None, pinned: bool, pin_unit_id: int | None) -> int | None:
    """У закреплённой части без объекта сохраняется отдельная цель закрепления."""
    if not pinned:
        return None
    return unit_id if unit_id is not None else pin_unit_id


def effective_pin(pinned: Mapping[int, int], live: Collection[int]) -> int | None:
    """Закрепление последней живой части, иначе последней прошедшей."""
    order = sorted(pinned, reverse=True)
    return next((pinned[i] for i in order if i in live), next((pinned[i] for i in order), None))


@dataclass(frozen=True, slots=True)
class PinState:
    unit_id: int | None
    pinned: bool
    pin_unit_id: int | None = None


@dataclass(frozen=True, slots=True)
class PinChanges:
    clear_ids: tuple[int, ...] = ()
    assignments: tuple[tuple[int, int], ...] = ()  # (часть сегмента, объект)


def plan_pin(parts: Mapping[int, PinState], live: Sequence[int], requested: int | None) -> PinChanges:
    """Неизменное закрепление сохраняет части. Авто снимает признаки и хранит объекты."""
    targets = {i: target for i, part in parts.items()
               if (target := pin_target(part.unit_id, part.pinned, part.pin_unit_id)) is not None}
    if requested == effective_pin(targets, set(live)):
        return PinChanges()
    if requested is None:
        return PinChanges(clear_ids=tuple(i for i, part in parts.items() if part.pinned))
    return PinChanges(assignments=tuple((i, requested) for i in live))
