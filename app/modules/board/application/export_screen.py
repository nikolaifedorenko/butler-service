"""Выгрузка шахматки в Excel (§8): обезличенная — ``stays.occupancy`` или ``stays.view``; полная —
``stays.export`` и ``stays.guests``. Каждая выгрузка — в журнале аудита."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from app.core.errors import Forbidden
from app.core.principal import Principal

from ..ports.export import ExportOperation, ExportReader
from .export import export_xlsx
from .views import Views


def export(operation: ExportOperation[ExportReader[Views]], principal: Principal, first: dt.date, last: dt.date,
           kind: Literal["full", "anon"]) -> tuple[bytes, str]:
    """Содержимое файла и его имя."""
    with operation.transaction():
        perms = operation.permissions(principal)
        if kind == "full" and not {"stays.export", "stays.guests"} <= perms:
            raise Forbidden("Полная выгрузка — с правами «Выгрузка» и «Профили гостей»")
        if kind == "anon" and not {"stays.occupancy", "stays.view"} & perms:
            raise Forbidden("Недостаточно прав для выгрузки")
        content = export_xlsx(operation.reader, first, last, kind)
        operation.record(principal, f"export:{kind}", {
            "kind": kind, "first": first.isoformat(), "last": last.isoformat(),
        })
        return content, f"shakhmatka_{kind}_{first.isoformat()}_{last.isoformat()}.xlsx"
