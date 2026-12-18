"""Сверки ответственных служб для экрана «Настройки → Обзор»."""
from __future__ import annotations

from ..ports.store import Services
from .recipients import service_chat_ids


def overview_checks(store: Services) -> list[dict]:
    """Активные службы без настроенного канала доставки."""
    out: list[dict] = []
    unavailable = store.unavailable_chat_ids()
    for s in store.active_services():
        chats = set(service_chat_ids(s)) - unavailable
        tg_ready = bool(s.use_telegram and chats)
        mail_ready = bool(s.use_email and "@" in (s.email_to or ""))
        if not (tg_ready or mail_ready):
            out.append({"code": "APP-SVC-NO-CHANNEL", "level": "warn", "screen": "night",
                        "text": (f"Ответственная служба «{s.name}»: канал доставки не настроен — "
                                 f"недостатки по её пунктам никуда не отправляются "
                                 f"(«Настройки → Ночной обход → Службы»)")})
    return out
