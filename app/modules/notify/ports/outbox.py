"""Хранение очереди. Все операции участвуют в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import NamedTuple, Protocol, TypedDict

QUEUED, SENDING = "queued", "sending"


class NewDelivery(TypedDict):
    """Снимок одной доставки, включая копии письма и порядок вложений."""
    domain: str
    ref_id: int
    ts: dt.datetime
    request_id: str | None
    actor_user_id: int | None
    actor_name: str
    recipient_id: int | None
    recipient_name: str
    channel: str
    target: str
    subject: str
    message: str
    cc: list[str]
    items: list[dict]
    media: list[int]
    media_count: int
    status: str
    attempts: int


class Delivery(Protocol):
    """Запись журнала в текущей сессии. Номер доступен после flush."""
    id: int
    domain: str
    ref_id: int
    request_id: str | None
    ts: dt.datetime
    actor_name: str
    recipient_id: int | None
    recipient_name: str
    channel: str
    target: str
    subject: str
    cc: list[str]
    message: str
    items: list[dict]
    media: list[int]
    telegram_progress: dict
    group_id: int | None
    smtp_pending: list[str]
    media_count: int
    status: str
    sending_at: dt.datetime | None
    error: str
    external_id: str
    attempts: int


class Receipt(TypedDict):
    """Принятая часть Telegram и новое время активности текущей попытки."""
    telegram_progress: dict
    sending_at: dt.datetime
    external_id: str
    media_count: int


class Outcome(TypedDict):
    """Итог попытки. smtp_pending содержит только явно отклонённые адреса."""
    external_id: str
    attempts: int
    status: str
    error: str
    smtp_pending: list[str]
    media_count: int


class Expired(NamedTuple):
    id: int
    domain: str
    ref_id: int
    channel: str
    attempts: int
    request_id: str | None


class PhotoInfo(Protocol):
    id: int
    path: str
    filename: str


class Outbox(Protocol):
    def photo(self, photo_id: int) -> PhotoInfo | None: ...
    def enqueue(self, snapshot: NewDelivery) -> Delivery: ...
    def group_id(self, row_id: int) -> int | None: ...
    def lock_group(self, group_id: int) -> None: ...
    def take(self, row_id: int, from_status: str, at: dt.datetime) -> Delivery | None: ...
    def update_claim(self, row: Delivery, change: Receipt | Outcome) -> bool:
        """Сравнить номер и время попытки, применить изменение при совпадении и перечитать запись."""
        ...
    def refresh(self, row: Delivery) -> None: ...
    def group(self, group_id: int) -> Sequence[Delivery]: ...
    def queued(self, ids: Sequence[int] | None) -> Sequence[Delivery]: ...
    def expire(self, before: dt.datetime, error: str) -> list[Expired]: ...
    def flush(self) -> None: ...
