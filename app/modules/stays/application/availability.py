"""Общие зависимости сценариев блоков и вывода объектов из эксплуатации."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..ports.availability import AvailabilityStore
from ..ports.reservations import PreviewStore
from .allocation import AllocationState
from .preview import Preview


@dataclass(frozen=True)
class Availability:
    store: AvailabilityStore
    preview: Preview[PreviewStore]
    allocate: Callable[[], AllocationState]
    unit_exists: Callable[[int], bool]
