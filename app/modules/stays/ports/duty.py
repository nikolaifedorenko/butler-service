"""DutyPort: смены и отсутствия батлеров на диапазон дат (§4.4, §5) — одним запросом,
против актуального Графика при каждом чтении; кэша, который мог бы устареть, нет."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Protocol

from app.core.principal import Principal

from ..domain.types import OFF, DutyDay  # noqa: F401  (порт отдаёт доменный тип)


class DutyPort(Protocol):
    def duty(self, employee_ids: Sequence[int], first: dt.date,
             last: dt.date) -> Mapping[tuple[int, dt.date], DutyDay]: ...


class ShiftPlan(Protocol):
    """Шаблон и график одного сотрудника в пределах текущей операции."""

    @property
    def kind(self) -> str: ...
    def lock_employee(self) -> None: ...
    def on_shift(self) -> bool: ...
    def add_preset(self) -> list[tuple[dt.datetime, dt.datetime]]: ...


class ShiftWriter(Protocol):
    def plan(self, principal: Principal, employee_id: int, day: dt.date, shift_type_id: int) -> ShiftPlan | None: ...
    def permissions(self, principal: Principal) -> set[str]: ...
