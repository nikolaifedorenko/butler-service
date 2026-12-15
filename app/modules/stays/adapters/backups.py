"""Копии шахматки на локальном диске. Запись выполняется под блокировкой модуля."""
from __future__ import annotations

import datetime as dt
import os
import re
from contextlib import suppress

from app.core.media import BASE_DIR

from ..ports.backups import BackupExists

BACKUP_DIR = BASE_DIR / "data" / "backups" / "stays"
BACKUP_NAME = re.compile(r"stays-\d{8}-\d{6}\.xlsx")


class LocalBackups:
    def save(self, at: dt.datetime, data: bytes) -> str:
        final = BACKUP_DIR / f"stays-{at:%Y%m%d-%H%M%S}.xlsx"
        tmp = final.with_name(final.name + ".part")
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        if final.exists():
            raise BackupExists
        try:
            with tmp.open("wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, final)
        except OSError:
            # Ошибка очистки не должна подменить исходную ошибку записи.
            with suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise
        return final.name

    def path(self, name: str) -> str | None:
        if not BACKUP_NAME.fullmatch(name):
            return None
        root = BACKUP_DIR.resolve()
        path = (root / name).resolve()
        if path.parent != root or not path.is_file():
            return None
        return str(path)
