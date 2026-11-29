"""Журнал аудита: модель AuditLog и функция audit() (ядро, R5).

Перенесено в core в фазе C1: AuditLog был в app/models/audit.py,
audit() — в app/auth.py. Запись журнала — сквозная инфраструктура: её вызывают
и api-роутеры, и сервисы, и (позже) интерфейсы модулей.
"""
from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .db import Base, Json, plain_json
from .request_trace import request_id
from .time import Moment, now

if TYPE_CHECKING:
    from .auth import Principal
    from .identity import User


class AuditLog(Base):
    """Кто и что менял (график, ручные отметки, настройки)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(Moment, default=now, index=True)
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_name: Mapped[str] = mapped_column(String(120), default="")
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(200), default="")
    request_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(Json, default=dict)

    actor: Mapped[Optional[User]] = relationship()  # noqa: F821 — разрешается реестром (User в core.identity)


def audit(db: Session, principal: Optional[Principal], action: str, target: str = "",
          payload: Optional[dict] = None) -> None:
    """Запись в журнал аудита (без commit — вызывающий код сам коммитит)."""
    db.add(AuditLog(
        actor_id=principal.user.id if principal else None,
        # «как сотрудник»: в журнал — кто вошёл на самом деле (actor_id — его же), AUTHZ-01
        actor_name=principal.actor_label if principal else "system",
        action=action, target=target, payload=plain_json(payload or {}),
        ts=now(), request_id=request_id.get(),
    ))
