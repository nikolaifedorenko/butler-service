"""Журнал аудита: кто, когда и что менял — поиск, фильтры, выгрузка."""
from __future__ import annotations

import datetime as dt
import json

from app.core.manifest import audit_titles
from app.core.time import local_iso, local_midnight
from app.modules.exchange.application.tables import write_csv

from ..ports.journal import Entry, Filters, JournalReader

CSV_HEADER = ["Время", "Кто", "Действие", "Объект", "Данные"]


def _filters(q: str, action: str, actor: str, date_from: dt.date | None, date_to: dt.date | None) -> Filters:
    return Filters(q, action, actor, local_midnight(date_from) if date_from else None,
                   local_midnight(date_to + dt.timedelta(days=1)) if date_to else None)


def _item(row: Entry, titles: dict[str, str]) -> dict:
    return {"id": row.id, "ts": local_iso(row.ts), "actor": row.actor_name, "action": row.action,
            "action_title": titles.get(row.action, row.action), "target": row.target,
            "payload": json.dumps(row.payload, ensure_ascii=False)}


def page(reader: JournalReader, *, q: str = "", action: str = "", actor: str = "", date_from: dt.date | None = None,
         date_to: dt.date | None = None, limit: int = 100, offset: int = 0) -> dict:
    """Страница журнала, новые записи первыми; actions — действия, которые в журнале встречались."""
    filters = _filters(q, action, actor, date_from, date_to)
    titles = audit_titles()
    total = reader.count(filters)
    rows = list(reader.entries(filters, max(1, min(limit, 500)), max(0, offset)))
    actions = sorted(reader.actions())
    return {"total": total, "items": [_item(r, titles) for r in rows],
            "actions": [{"action": a, "title": titles.get(a, a)} for a in actions]}


def export_csv(reader: JournalReader, *, q: str = "", action: str = "", actor: str = "",
               date_from: dt.date | None = None, date_to: dt.date | None = None) -> bytes:
    """Журнал по фильтрам в CSV, не больше 20 000 записей."""
    titles = audit_titles()
    rows = reader.entries(_filters(q, action, actor, date_from, date_to), 20_000, None)
    items = (_item(r, titles) for r in rows)
    return write_csv(CSV_HEADER, ([i["ts"], i["actor"], i["action_title"], i["target"], i["payload"]] for i in items))
