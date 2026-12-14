"""Хранилище уведомлений в сессии вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings_store import Setting

from .orm import NotifyChat, NotifyDispatch, NotifyTemplate, ResponsibilityService


class SqlNotifyStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def flush(self) -> None:
        self.db.flush()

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

    def delivery(self, dispatch_id: int) -> NotifyDispatch | None:
        return self.db.get(NotifyDispatch, dispatch_id)

    def latest(self, limit: int) -> list[NotifyDispatch]:
        return list(self.db.scalars(select(NotifyDispatch)
                                    .order_by(NotifyDispatch.ts.desc(), NotifyDispatch.id.desc()).limit(limit)))

    def by_domain(self, domain: str, ref_id: int | None, limit: int) -> list[NotifyDispatch]:
        query = select(NotifyDispatch).where(NotifyDispatch.domain == domain)
        if ref_id is not None:
            query = query.where(NotifyDispatch.ref_id == ref_id)
        return list(self.db.scalars(query.order_by(NotifyDispatch.ts.desc(), NotifyDispatch.id.desc()).limit(limit)))
