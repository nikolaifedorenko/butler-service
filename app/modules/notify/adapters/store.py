"""Хранилище уведомлений в сессии вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.settings_store import Setting

from ..domain.telegram import Group
from .orm import NotifyChat, NotifyTemplate, NotifyUpdate, ResponsibilityService
from .outbox import SqlOutbox


class SqlNotifyStore(SqlOutbox):
    def services_by_id(self, ids: set[int]) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService).where(ResponsibilityService.id.in_(ids)))

    def unavailable_chat_ids(self) -> set[int]:
        # Старые группы без записи в каталоге остаются получателями до события о выходе.
        return set(self.db.scalars(select(NotifyChat.chat_id).where(
            NotifyChat.chat_id < 0, NotifyChat.available.is_(False))))

    def active_services(self) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService)
                               .where(ResponsibilityService.active.is_(True))
                               .order_by(ResponsibilityService.sort_order, ResponsibilityService.id))

    def services(self) -> Iterable[ResponsibilityService]:
        return self.db.scalars(select(ResponsibilityService))

    def chats(self, *, ordered: bool) -> Iterable[NotifyChat]:
        query = select(NotifyChat).where(NotifyChat.chat_id < 0, NotifyChat.kind != "private")
        if ordered:
            query = query.order_by(NotifyChat.title, NotifyChat.chat_id)
        return self.db.scalars(query)

    def accept_update(self, update_id: int) -> bool:
        stmt = insert(NotifyUpdate).values(update_id=update_id).on_conflict_do_nothing()
        return self.db.scalar(stmt.returning(NotifyUpdate.update_id)) is not None

    def record_group(self, update_id: int, group: Group, seen: dt.datetime) -> None:
        # Дата первична, поскольку после недели простоя Telegram меняет последовательность ID.
        order = f"{group.timestamp:013d}:{update_id:018d}"
        self.db.execute(insert(NotifyChat).values(chat_id=group.chat_id, first_seen=seen, last_seen=seen)
                        .on_conflict_do_nothing(index_elements=[NotifyChat.chat_id]))
        row = self.db.execute(select(NotifyChat).where(NotifyChat.chat_id == group.chat_id)
                              .with_for_update().execution_options(populate_existing=True)).scalar_one()
        # Позднее сообщение о названии не отменяет более раннего выхода бота.
        if order > row.title_order:
            row.title_order = order
            row.kind = group.kind
            row.title = group.title or row.title
            row.username = group.username
            row.last_seen = seen
        if group.available is not None and order > row.member_order:
            row.member_order = order
            row.available = group.available
        self.db.flush()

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
