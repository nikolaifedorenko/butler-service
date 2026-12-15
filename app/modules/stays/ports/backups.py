"""Сохранение и выдача копии перед начальной загрузкой шахматки."""
from __future__ import annotations

import datetime as dt
from typing import Protocol


class BackupExists(Exception):
    """Имя копии уже занято. Существующий файл запрещено заменять."""


class Backups(Protocol):
    def save(self, at: dt.datetime, data: bytes) -> str:
        """Вернуть имя готовой копии. При отказе возможны BackupExists и OSError."""
        ...

    def path(self, name: str) -> str | None:
        """Проверенный абсолютный путь готового файла или None для недоступного имени."""
        ...
