"""Сценарии для потребителей, передающих открытую сессию (включая публичный API notify)."""
from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from ..ports.store import NotifyStore
from . import config, recipients, templates

_factory: Callable[[Session], NotifyStore]


def set_notify_store(factory: Callable[[Session], NotifyStore]) -> None:
    global _factory
    _factory = factory


def notify_store(db: Session) -> NotifyStore:
    return _factory(db)


def load_config(db: Session) -> config.NotifyConfig:
    return config.load_config(notify_store(db))


def save_config(db: Session, values: dict, *, allow_secrets: bool = True) -> dict:
    return config.save_config(notify_store(db), values, allow_secrets=allow_secrets)


def group_by_service(db: Session, rows: list[dict]) -> list[dict]:
    return recipients.group_by_service(notify_store(db), rows)


def template_of(db: Session, domain: str) -> str:
    return templates.template_of(notify_store(db), domain)
