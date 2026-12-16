"""Проверка всей команды перед записью настроек."""
from collections.abc import Collection, Iterable

from app.core.errors import Validation


def validate_keys(keys: Iterable[str], allowed: Collection[str]) -> None:
    for key in keys:
        if key not in allowed:
            raise Validation(f"Неизвестный параметр: {key}")
