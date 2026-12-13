"""Модели ответов API (ADR-0013, раздел 4)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    """Основа модели ответа: поле, которого нет в модели, — ошибка, а не молча отброшенные данные."""

    model_config = ConfigDict(extra="forbid")


class PhotoOut(ApiModel):
    """Фото или видео, приложенное к записи (``core.media.photos_of``)."""

    id: int
    filename: str
    size: int
    media_type: str
    url: str                    # пусто, если файла уже нет
    missing: bool
    uploaded_by_name: str
    created_at: str | None   # местное время объекта


class Ok(ApiModel):
    """Ответ операции, у которой нет данных для интерфейса."""

    ok: bool = True


class ErrorOut(ApiModel):
    """Сообщение прикладной ошибки."""

    detail: str


class RequestIssue(BaseModel):
    """Поля ошибки, которые FastAPI возвращает для некорректного запроса."""

    type: str
    loc: list[str | int]
    msg: str
    input: Any                    # отклонённое значение
    ctx: dict[str, Any] = Field(default_factory=dict)  # параметры ограничения, если они есть


class ValidationErrorOut(ApiModel):
    """Ответ 422 от прикладного правила или проверки полей запроса."""

    detail: str | list[RequestIssue]
