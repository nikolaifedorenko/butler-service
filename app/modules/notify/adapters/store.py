"""Хранилище уведомлений в сессии вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager

from sqlalchemy import select

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.settings_store import Setting

from .orm import NotifyChat, NotifyTemplate, ResponsibilityService
from .outbox import SqlOutbox


class SqlNotifyStore(SqlOutbox):
    def services_by_id(self, ids: set[int]) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService).where(ResponsibilityService.id.in_(ids)))

    def active_services(self) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService)
                               .where(ResponsibilityService.active.is_(True))
                               .order_by(ResponsibilityService.sort_order, ResponsibilityService.id))

    def services(self) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService))

    def chats(self, *, ordered: bool) -> Iterable[NotifyChat]:
        query = select(NotifyChat)
        if ordered:
            query = query.order_by(NotifyChat.title, NotifyChat.chat_id)
        return self.db.scalars(query)

    def add_chat(self, chat_id: int, title: str, username: str, kind: str, seen: dt.datetime) -> None:
        self.db.add(NotifyChat(chat_id=chat_id, title=title, username=username, kind=kind,
                               first_seen=seen, last_seen=seen))

    def template(self, domain: str) -> NotifyTemplate | None:
        return self.db.scalar(select(NotifyTemplate).where(NotifyTemplate.domain == domain))

    def templates(self) -> Iterable[NotifyTemplate]:
        return self.db.scalars(select(NotifyTemplate))

    def new_template(self, domain: str, text: str, *, persist: bool) -> NotifyTemplate:
        row = NotifyTemplate(domain=domain, text=text)
        if persist:
            self.db.add(row)
        return row

    def parameters(self, keys: Iterable[str]) -> Iterable[Setting]:
        return self.db.scalars(select(Setting).where(Setting.key.in_(list(keys))))

    def parameter(self, key: str) -> Setting | None:
        return self.db.get(Setting, key)

    def add_parameter(self, key: str, value: str) -> None:
        self.db.add(Setting(key=key, value=value))

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)
