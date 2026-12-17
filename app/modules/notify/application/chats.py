"""Каталог служб и подтверждение личного чата через единый Webhook."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from app.core.operation import Commit, atomic
from app.core.time import local_iso, now

from ..domain.telegram import Group, PrivateStart
from ..ports.store import Chat, Chats
from .dispatch import notify_store

type ConfirmChat = Callable[[Commit, str, int, dt.datetime], bool]
_confirm: ConfirmChat


def set_chat_confirmation(confirm: ConfirmChat) -> None:
    global _confirm
    _confirm = confirm


@atomic(notify_store)
def receive(db: Commit, update_id: int, event: Group | PrivateStart) -> None:
    """Отказ обработчика откатывает и отметку о приёме события."""
    store = notify_store(db)
    if not store.accept_update(update_id):
        return
    if isinstance(event, Group):
        store.record_group(update_id, event, now())
    else:
        _confirm(db, event.token, event.chat_id, now())


def chat_dict(c: Chat, *, used_by: list[str] | None = None) -> dict:
    return {
        "available": c.available, "id": c.id, "chat_id": c.chat_id, "title": c.title or f"чат {c.chat_id}",
        "username": c.username or "", "kind": c.kind or "group",
        "first_seen": local_iso(c.first_seen, "seconds"),
        "last_seen": local_iso(c.last_seen, "seconds"),
        "used_by": used_by or [],
    }


def list_chats(store: Chats) -> list[dict]:
    """Каталог чатов + какие службы их используют (видно, кому чат уже закреплён)."""
    usage: dict[int, list[str]] = {}
    for svc in store.services():
        for cid in svc.chat_ids:
            usage.setdefault(int(cid), []).append(svc.name)
    rows = store.chats(ordered=True)
    return [chat_dict(c, used_by=usage.get(c.chat_id, [])) for c in rows]
