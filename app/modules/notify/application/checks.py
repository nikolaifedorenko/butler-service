"""Сверки ответственных служб для экрана «Настройки → Обзор»."""
from __future__ import annotations

from ..ports.store import Services


def overview_checks(store: Services) -> list[dict]:
    """Активные службы без настроенного канала доставки."""
    out: list[dict] = []
    for s in store.active_services():
        chats = s.chat_ids
        tg_ready = bool(s.use_telegram and chats)
        mail_ready = bool(s.use_email and "@" in (s.email_to or ""))
        if not (tg_ready or mail_ready):
            out.append({"code": "APP-SVC-NO-CHANNEL", "level": "warn", "screen": "night",
                        "text": (f"Ответственная служба «{s.name}»: канал доставки не настроен — "
                                 f"недостатки по её пунктам никуда не отправляются "
                                 f"(«Настройки → Ночной обход → Службы»)")})
    return out
