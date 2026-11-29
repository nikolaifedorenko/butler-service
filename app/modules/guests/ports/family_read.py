"""Данные для чтения семейного дерева без зависимости от SQL."""

import datetime as dt
from dataclasses import dataclass
from typing import Protocol

from ..domain.family_tree import FamilyRelation


@dataclass(frozen=True)
class FamilyEdge:
    id: int
    kind: str
    a: int                          # для parent — родитель, b — ребёнок
    b: int
    former: bool
    marriage_start: dt.date | None
    marriage_end: dt.date | None

    @property
    def relation(self) -> FamilyRelation:
        return self.a, self.b, self.kind, self.former


@dataclass(frozen=True)
class FamilyPerson:
    id: int
    last_name: str
    first_name: str
    middle_name: str
    phone: str
    birth_date: dt.date | None
    gender: str
    special: bool
    vip_code: str


class FamilyReadPort(Protocol):
    def touching(self, ids: set[int]) -> list[FamilyEdge]:
        """Первичные связи хотя бы с одним человеком из ids, по возрастанию id связи."""
        ...

    def within(self, ids: set[int]) -> list[FamilyEdge]:
        """Первичные связи, обе стороны которых входят в ids, по возрастанию id связи."""
        ...

    def profiles(self, ids: set[int]) -> list[FamilyPerson]: ...
