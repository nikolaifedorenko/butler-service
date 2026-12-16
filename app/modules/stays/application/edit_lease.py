"""Операции с блокировкой редактирования внутри транзакции брони."""
from __future__ import annotations

import secrets
from collections.abc import Iterable

from app.core.errors import Conflict, Unauthorized
from app.core.principal import Principal
from app.core.time import now

from ..domain.edit_lease import EditLease, LeaseDenied, lease_deadline, require_write_access
from ..ports.edit_lease import EditLeaseStore


class EditLeaseConflict(Conflict):
    def __init__(self, editor: str | None = None) -> None:
        text = (f"Бронь редактирует {editor}. Карточка доступна для просмотра."
                if editor else "Время редактирования истекло. Сохраните введённый текст и откройте бронь заново.")
        super().__init__(text)
        self.editor = editor

    @property
    def detail(self) -> dict[str, str | bool | None]:
        return {"message": self.message, "edit_lease": True, "editor": self.editor}


def editor(store: EditLeaseStore, reservation_id: int, group_id: int | None) -> str | None:
    leases = store.active([reservation_id], [group_id], now())
    return leases[0].editor if leases else None


def reserve(store: EditLeaseStore, principal: Principal, reservation_id: int, group_id: int | None) -> str:
    session_id = principal.session_id
    if session_id is None:
        raise Unauthorized("Войдите в систему, чтобы редактировать бронь")
    leases = store.active([reservation_id], [group_id], now())
    if leases:
        raise EditLeaseConflict(leases[0].editor)
    token = secrets.token_hex(16)
    store.save(EditLease(reservation_id, session_id, token, principal.name), lambda: lease_deadline(now()))
    return token


def guard(store: EditLeaseStore, principal: Principal, reservation_ids: Iterable[int],
          groups: Iterable[int | None], *, editing_id: int | None = None,
          token: str | None = None) -> EditLease | None:
    leases = store.active(reservation_ids, groups, now(), lock=True)
    try:
        return require_write_access(leases, principal.session_id, editing_id=editing_id, token=token)
    except LeaseDenied as denied:
        raise EditLeaseConflict(denied.editor) from denied


def renew(store: EditLeaseStore, principal: Principal, reservation_id: int, group_id: int | None, token: str) -> None:
    guard(store, principal, [reservation_id], [group_id], editing_id=reservation_id, token=token)
    store.extend(reservation_id, lease_deadline(now()))


def release(store: EditLeaseStore, principal: Principal, reservation_id: int, token: str) -> None:
    lease = store.get_locked(reservation_id)
    if lease is not None and lease.is_owned_by(principal.session_id, token):
        store.remove(reservation_id)
