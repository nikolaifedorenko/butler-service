"""Операции с изменяемой записью справочника."""
from collections.abc import Callable
from typing import Protocol


class DictionaryWriter(Protocol):
    def add(self, instance: object) -> None: ...
    def get[T](self, entity: type[T], ident: int) -> T | None: ...
    def flush(self) -> None: ...


def upsert_row[T](db: DictionaryWriter, model: type[T], rid: int | None, data: dict, fields: tuple[str, ...],
                  snapshot: Callable[[T, tuple[str, ...]], dict], not_found: Exception) -> tuple[T, dict]:
    """Сохранить разрешённые поля и вернуть исходные значения для аудита без фиксации транзакции."""
    if rid is None:
        row = model()
        db.add(row)
        before: dict = {}
    else:
        existing = db.get(model, rid)
        if existing is None:
            raise not_found
        row = existing
        before = snapshot(row, fields)
    for key in fields:
        if key != "id" and key in data:
            setattr(row, key, data[key])
    db.flush()
    return row, before
