"""Внешний идентификатор записи: «система, экземпляр, id» (ADR-0013, раздел о внешних идентификаторах).

Запись, пришедшая из другой системы (Fidelio и т. п.), помнит, откуда она: ``ext_system`` — система,
``ext_instance`` — какой именно её экземпляр (пустая строка, пока экземпляр один), ``ext_id`` — её
номер в этой системе. Тройка уникальна: повторный импорт находит запись и обновляет её, а не создаёт
вторую. Запись, заведённая руками, ``ext_id`` не имеет — уникальность на неё не действует (NULL в
уникальном индексе PostgreSQL не равны друг другу).

``ext_system`` бывает и без ``ext_id``: так демо-данные помечены «demo».
"""
from __future__ import annotations

from typing import Protocol

from .schemas import ApiModel


class ExternalRef(ApiModel):
    """Внешний идентификатор в запросах и ответах API."""

    system: str
    instance: str = ""
    id: str


class ExternalFields(Protocol):
    ext_system: str
    ext_instance: str
    ext_id: str | None


def external_of(row: ExternalFields) -> dict[str, str] | None:
    """Идентификатор записи для ответа API; ``None``, если запись заведена не из внешней системы."""
    if row.ext_id is None:
        return None
    return {"system": row.ext_system, "instance": row.ext_instance, "id": row.ext_id}


def set_external(row: ExternalFields, ref: ExternalRef) -> None:
    row.ext_system, row.ext_instance, row.ext_id = ref.system, ref.instance, ref.id
