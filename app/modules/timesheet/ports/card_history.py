"""Контракт хранения данных одной операции."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .calculations import AdjustmentRow
from .records import (
    BlockAssignment,
)


class CardHistory(Protocol):
    def blocks(self, employee_id: int) -> Sequence[BlockAssignment]: ...
    def adjustments(self, employee_id: int) -> Sequence[AdjustmentRow]: ...
