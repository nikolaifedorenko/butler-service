"""Проверка привязки смены к виду заявления."""
from ..ports.statements import KindLookup


def statement_kind_exists(catalog: KindLookup, code: str) -> bool:
    return catalog.kind_exists(code)
