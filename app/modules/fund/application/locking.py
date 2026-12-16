"""Замок модуля на время записи: распределение по объектам пересчитывает назначения всех
будущих броней, поэтому две записи одновременно не должны читать одно и то же состояние.
Транзакционный advisory-lock PostgreSQL: снимается с концом транзакции."""
from __future__ import annotations

from app.core.operation import Commit

from .fund import draft_store


def lock_module(db: Commit) -> None:
    draft_store(db).lock()
