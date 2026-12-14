"""Хранилище подписок и повторная проверка состояния устройства в момент доставки."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager

from sqlalchemy import Select, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.identity import User, UserSession
from app.core.permissions import effective_permissions
from app.modules.people.application import Employee

from ..ports.store import Device, Recipient
from .orm import PushSubscription


def _active_devices(assignee_id: int, public_key: str, moment: dt.datetime) -> Select[PushSubscription]:
    return (
        select(PushSubscription)
        .join(User, User.id == PushSubscription.user_id)
        .join(Employee, Employee.id == PushSubscription.employee_id)
        .join(UserSession, UserSession.id == PushSubscription.session_id)
        .where(
            PushSubscription.employee_id == assignee_id,
            PushSubscription.vapid_public_key == public_key,
            User.is_active.is_(True),
            User.employee_id == PushSubscription.employee_id,
            Employee.active.is_(True),
            Employee.deleted_at.is_(None),
            UserSession.impersonated.is_(False),
            UserSession.user_id == PushSubscription.user_id,
            UserSession.employee_id == PushSubscription.employee_id,
            UserSession.expires_at > moment,
        )
    )


class SqlPushStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._locked: PushSubscription

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def permissions(self, user_id: int, role: str) -> set[str]:
        return effective_permissions(self.db, user_id, role)

    def register(self, user_id: int, employee_id: int, session_id: int, endpoint: str,
                 p256dh: str, auth: str, public_key: str) -> bool:
        device = {"session_id": session_id, "p256dh": p256dh, "auth": auth, "vapid_public_key": public_key}
        stmt = insert(PushSubscription).values(endpoint=endpoint, user_id=user_id, employee_id=employee_id, **device)
        accepted = self.db.scalar(stmt.on_conflict_do_update(
            index_elements=[PushSubscription.endpoint],
            set_=device,
            where=(PushSubscription.user_id == user_id) & (PushSubscription.employee_id == employee_id),
        ).returning(PushSubscription.id))
        return accepted is not None

    def revoke(self, user_id: int, employee_id: int, session_id: int, endpoint: str) -> None:
        self.db.execute(delete(PushSubscription).where(
            PushSubscription.endpoint == endpoint,
            PushSubscription.user_id == user_id,
            PushSubscription.employee_id == employee_id,
            PushSubscription.session_id == session_id,
        ))

    def devices(self, assignee_id: int, public_key: str, moment: dt.datetime) -> list[Device]:
        rows = self.db.scalars(_active_devices(assignee_id, public_key, moment))
        return [Device(row.id, row.session_id) for row in rows]

    def lock_recipient(self, assignee_id: int, public_key: str, moment: dt.datetime,
                       subscription_id: int, session_id: int) -> Recipient | None:
        row = self.db.execute(
            _active_devices(assignee_id, public_key, moment).add_columns(User.role).where(
                PushSubscription.id == subscription_id,
                PushSubscription.session_id == session_id,
            ).with_for_update(of=PushSubscription)
        ).one_or_none()
        if row is None:
            return None
        device, role = row
        self._locked = device
        return Recipient(device.user_id, role, device.endpoint, device.p256dh, device.auth)

    def delete_locked(self) -> None:
        self.db.delete(self._locked)
