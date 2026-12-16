"""Сценарии видят открытый ключ и отправителя, закрытый ключ остаётся в адаптере."""
from collections.abc import Callable
from dataclasses import dataclass


class UnsafeAddress(Exception):
    """Разрешённое имя push-службы не указывает на публичный адрес."""


class TransientPushError(Exception):
    """Транспорт не подтвердил приём Web Push. Очередь повторит попытку."""


@dataclass(frozen=True)
class PushClient:
    public_key: str
    send: Callable[[str, str, str, int], int]


@dataclass(frozen=True)
class PushServices:
    client: Callable[[], PushClient | None]
    validate: Callable[[str, str, str], None]
