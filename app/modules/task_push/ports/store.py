"""Доступ к подпискам в транзакции запроса или обработчика назначения."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Device:
    id: int
    session_id: int


@dataclass(frozen=True)
class Recipient:
    user_id: int
    role: str
    endpoint: str = field(repr=False)
    p256dh: str = field(repr=False)
    auth: str = field(repr=False)


class PushStore(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def permissions(self, user_id: int, role: str) -> set[str]: ...
    def register(self, user_id: int, employee_id: int, session_id: int, endpoint: str,
                 p256dh: str, auth: str, public_key: str) -> bool: ...
    def revoke(self, user_id: int, employee_id: int, session_id: int, endpoint: str) -> None: ...
    def devices(self, assignee_id: int, public_key: str, moment: dt.datetime) -> list[Device]: ...
    def lock_recipient(self, assignee_id: int, public_key: str, moment: dt.datetime,
                       subscription_id: int, session_id: int) -> Recipient | None: ...
    def delete_locked(self) -> None: ...
