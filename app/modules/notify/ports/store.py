"""Контракты справочников и параметров уведомлений в текущей транзакции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Protocol

from app.core.operation import OperationStore

from ..domain.telegram import Group
from .outbox import Delivery, Outbox


class Service(Protocol):
    id: int
    name: str
    sort_order: int
    active: bool
    use_telegram: bool
    use_email: bool
    email_to: str
    email_copy: str
    chat_ids: list[int]
    note: str


class Chat(Protocol):
    id: int
    chat_id: int
    title: str
    username: str
    kind: str
    available: bool
    first_seen: dt.datetime
    last_seen: dt.datetime


class Template(Protocol):
    domain: str
    text: str


class Parameter(Protocol):
    key: str
    value: str


class Services(Protocol):
    def services_by_id(self, ids: set[int]) -> Iterable[Service]: ...
    def unavailable_chat_ids(self) -> set[int]: ...
    def active_services(self) -> Iterable[Service]: ...


class Chats(Protocol):
    def services(self) -> Iterable[Service]: ...
    def chats(self, *, ordered: bool) -> Iterable[Chat]: ...
    def accept_update(self, update_id: int) -> bool: ...
    def record_group(self, update_id: int, group: Group, seen: dt.datetime) -> None: ...
    def flush(self) -> None: ...


class Templates(Protocol):
    def template(self, domain: str) -> Template | None: ...
    def templates(self) -> Iterable[Template]: ...
    def new_template(self, domain: str, text: str, *, persist: bool) -> Template: ...
    def flush(self) -> None: ...


class Parameters(Protocol):
    def parameters(self, keys: Iterable[str]) -> Iterable[Parameter]: ...
    def parameter(self, key: str) -> Parameter | None: ...
    def add_parameter(self, key: str, value: str) -> None: ...
    def flush(self) -> None: ...


class Journal(Protocol):
    """Возвращает записи текущей сессии, включая обновления после захвата доставки."""

    def delivery(self, dispatch_id: int) -> Delivery | None: ...
    def latest(self, limit: int) -> Sequence[Delivery]: ...
    def by_domain(self, domain: str, ref_id: int | None, limit: int) -> Sequence[Delivery]: ...


class NotifyStore(OperationStore, Services, Chats, Templates, Parameters, Journal, Outbox, Protocol):
    """Все операции используют одну сессию вызывающего сценария."""
