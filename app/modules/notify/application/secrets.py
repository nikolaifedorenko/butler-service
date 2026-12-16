"""Операции с секретами уведомлений через порт шифрования."""
from collections.abc import Iterable

from ..ports.store import Parameters
from .services import delivery_services


def check_key_config() -> None:
    delivery_services().secrets.check_key_config()


def encrypt_stored_secrets(store: Parameters, keys: Iterable[str]) -> int:
    """При запуске перешифровать читаемые значения, сохранив остальные как есть."""
    rows = {row.key: row for row in store.parameters(keys) if row.value}
    changed = delivery_services().secrets.rotate({key: row.value for key, row in rows.items()})
    for key, value in changed.items():
        rows[key].value = value
    if changed:
        store.flush()
    return len(changed)
