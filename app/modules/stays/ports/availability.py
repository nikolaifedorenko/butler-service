"""Блоки и недоступные объекты в сессии вызывающей операции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Protocol

from app.core.principal import Principal

from .allocation import OutOfOrder


class Block(Protocol):
    id: int
    title: str
    start: dt.date
    end: dt.date
    version: int
    created_at: dt.datetime


class BlockNight(Protocol):
    block_id: int
    category_id: int
    night: dt.date
    quantity: int


class Ooo(OutOfOrder, Protocol):
    version: int
    author_id: int | None
    created_at: dt.datetime


class AvailabilityStore(Protocol):
    """При refresh=True перечитать версию после ожидания блокировки шахматки."""

    def block(self, bid: int, *, refresh: bool = False) -> Block | None: ...
    def blocks(self, first: dt.date | None, last: dt.date | None) -> Iterable[Block]: ...
    def new_block(self, title: str, start: dt.date, end: dt.date, author_id: int | None) -> Block: ...
    def delete_block(self, row: Block) -> None: ...
    def nights(self, bid: int) -> Iterable[BlockNight]: ...
    def nights_of(self, ids: list[int]) -> Iterable[BlockNight]: ...
    def replace_nights(self, bid: int, nights: Iterable[tuple[int, dt.date, int]]) -> None: ...
    def hold(self, oid: int, *, refresh: bool = False) -> Ooo | None: ...
    def holds(self, first: dt.date | None, last: dt.date | None) -> Iterable[Ooo]: ...
    def holds_for_unit(self, uid: int, start: dt.date, end: dt.date) -> Iterable[Ooo]: ...
    def new_hold(self, author_id: int | None) -> Ooo: ...
    def delete_hold(self, row: Ooo) -> None: ...
    def authors(self, ids: set[int]) -> dict[int, str]: ...
    def flush(self) -> None: ...
    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None: ...
