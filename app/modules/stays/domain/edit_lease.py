"""Право сессии с текущим токеном на редактирование брони."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from hmac import compare_digest

EDIT_TTL = dt.timedelta(minutes=2)


@dataclass(frozen=True, slots=True)
class EditLease:
    reservation_id: int
    session_id: int
    token: str
    editor: str

    def is_owned_by(self, session_id: int | None, token: str) -> bool:
        return self.session_id == session_id and compare_digest(self.token, token)


class LeaseDenied(Exception):
    def __init__(self, editor: str | None = None) -> None:
        super().__init__(editor)
        self.editor = editor


def lease_deadline(instant: dt.datetime) -> dt.datetime:
    return instant + EDIT_TTL


def require_write_access(active_leases: Iterable[EditLease], session_id: int | None, *,
                         editing_id: int | None = None, token: str | None = None) -> EditLease | None:
    """Проверить все активные блокировки брони и затронутых групп."""
    owner = None
    for lease in active_leases:
        if token is None or lease.reservation_id != editing_id or not lease.is_owned_by(session_id, token):
            raise LeaseDenied(lease.editor)
        owner = lease
    if token is not None and owner is None:
        raise LeaseDenied()
    return owner
