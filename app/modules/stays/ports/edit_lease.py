"""Хранилище блокировок в транзакции бронирования."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from typing import Protocol

from ..domain.edit_lease import EditLease


class EditLeaseStore(Protocol):
    """Мутации выполняются под общим замком шахматки и в транзакции вызывающей операции."""

    def active(self, reservation_ids: Iterable[int], group_ids: Iterable[int | None],
               instant: dt.datetime, *, lock: bool = False) -> list[EditLease]:
        """Блокировки со сроком строго позже instant, в порядке ID брони."""
        ...

    def get_locked(self, reservation_id: int) -> EditLease | None:
        """Заблокировать и прочитать запись, в том числе истёкшую."""
        ...

    def save(self, lease: EditLease, deadline: Callable[[], dt.datetime]) -> None:
        """Записать новую блокировку, вычислив срок после блокирующего чтения."""
        ...

    def extend(self, reservation_id: int, expires_at: dt.datetime) -> None: ...
    def remove(self, reservation_id: int) -> None: ...
