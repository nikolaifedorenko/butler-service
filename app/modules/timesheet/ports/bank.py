"""BankPort (2.6): остаток и шаг из смежного закрытия (RUL-BANK-CONTINUITY).
Только корректировки своего периода (RUL-BANK-CONTINUITY)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ..domain.types.entities import Adjustment, OpeningBank, Period


class BankPort(Protocol):
    def opening(self, employee_id: str, period: Period) -> OpeningBank | None:
        """None, если смежного закрытия нет."""
        ...

    def adjustments(self, employee_id: str, period: Period) -> Sequence[Adjustment]: ...
