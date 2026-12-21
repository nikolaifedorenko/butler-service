"""Общее для фонда и всего, что выше: ошибки ввода и конфликта состояния, разница полей для
журнала аудита. Категории и объекты — версиями с даты: читаются
через fund_versions, пишутся через fund_drafts."""
from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from app.core.errors import Validation
from app.core.operation import Commit

from ..ports.drafts import DraftStore


class FundError(Validation):
    """Ошибка ввода справочника → 422. Остальные отказы шахматки — её наследники со своим статусом."""


class FundConflict(FundError):
    """Состояние не позволяет операцию (занятый код, есть зависимые записи) → 409."""

    status_code = 409


class StaleFundPreview(FundError):
    """Подтверждение относится к другой проверке файла или состояния фонда."""

    status_code = 412


class StaleFundDraft(FundConflict):
    def __init__(self) -> None:
        super().__init__("Черновик изменился или закрыт. Откройте актуальный черновик и проверьте свои изменения.")

    @property
    def detail(self) -> dict:
        return {"message": self.message, "code": "stale_fund_draft"}


def plain(v: Any) -> Any:
    return float(v) if isinstance(v, Decimal) else v


def as_dict(row: object, fields: tuple[str, ...]) -> dict:
    return {f: plain(getattr(row, f)) for f in fields}


def changes(before: dict, after: dict) -> dict:
    """Разница полей для журнала аудита: {поле: [было, стало]}."""
    return {k: [before.get(k), after.get(k)] for k in after if before.get(k) != after.get(k)}


_draft_store: Callable[[Commit], DraftStore]


def set_draft_store(factory: Callable[[Commit], DraftStore]) -> None:
    global _draft_store
    _draft_store = factory


def draft_store(db: Commit) -> DraftStore:
    """Тот же контекст записи для фонда, бронирований и демо-загрузки."""
    return _draft_store(db)
