"""Документы: DOCX по описанию, шаблоны с плейсхолдерами {field}, PDF из DOCX.

Пример:
    write_docx(Document([text("НОЧНОЙ ОТЧЁТ", bold=True, size=14, align="center")]))
"""
from __future__ import annotations

import time
from contextlib import AbstractContextManager
from pathlib import Path

from ..domain.documents import (  # noqa: F401 — публичные типы описания документа
    Document,
    Font,
    Page,
    Paragraph,
    Picture,
    Run,
    Table,
    TCell,
    text,
)
from ..ports import DocumentCodec, PdfConverter, PdfFactory, PdfUnavailable, TemplateStore

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"

_store: TemplateStore[Path]
_codec: DocumentCodec[Path]
_default_pdf: PdfFactory


def configure(store: TemplateStore[Path], codec: DocumentCodec[Path], default_pdf: PdfFactory) -> None:
    global _store, _codec, _default_pdf
    _store, _codec, _default_pdf = store, codec, default_pdf


def write_docx(document: Document) -> bytes:
    return _codec.write(document)


def template_path(name: str) -> Path | None:
    return _store.template_path(name)


def read_template(name: str) -> AbstractContextManager[Path | None]:
    return _store.read_template(name)


def edit_template(name: str) -> AbstractContextManager[None]:
    return _store.edit_template(name)


def save_template(name: str, data: bytes) -> Path:
    return _store.save_template(name, data, _codec.check_template)


def delete_template(name: str) -> bool:
    return _store.delete_template(name)


def template_placeholders(path: Path) -> set[str]:
    """Имена плейсхолдеров {field}, встречающихся в шаблоне."""
    return _codec.placeholders(path)


def fill_template(name: str, values: dict, fallback_text: str) -> bytes:
    """DOCX по шаблону name с подставленными значениями: шрифты, стили, колонтитулы и подложка
    шаблона сохраняются. Шаблон не загружен — документ из fallback_text (строка — абзац)."""
    with read_template(name) as path:
        return _codec.fill(path, values, fallback_text)


# ─────────────────────────── PDF ───────────────────────────
_HEALTH_TTL_SECONDS = 15.0
_converter: PdfConverter | None = None
_converter_ready = False
_health: tuple[float, str] | None = None       # (когда проверено, "" — сервис отвечает, иначе причина)


def set_pdf_converter(converter: PdfConverter | None) -> None:
    """Подменить преобразователь (тесты, composition root); None — вернуть настройку по умолчанию."""
    global _converter, _converter_ready, _health
    _converter, _converter_ready, _health = converter, converter is not None, None


def _pdf_converter() -> PdfConverter | None:
    global _converter, _converter_ready
    if not _converter_ready:
        _converter = _default_pdf()
        _converter_ready = True
    return _converter


def _unconfigured() -> str:
    return "сервис PDF не настроен (задайте GOTENBERG_URL)."


def docx_to_pdf(docx_bytes: bytes, filename: str = "document.pdf") -> tuple[bytes | None, str]:
    """PDF из DOCX. Возвращает (байты или None, чем сделано либо почему не вышло)."""
    converter = _pdf_converter()
    if converter is None:
        return None, _unconfigured()
    try:
        return converter.convert(docx_bytes, filename), "gotenberg"
    except PdfUnavailable as exc:
        return None, str(exc)


def pdf_error() -> str:
    """Почему PDF недоступен ("" — доступен). Ответ сервиса запоминается на несколько секунд."""
    global _health
    converter = _pdf_converter()
    if converter is None:
        return _unconfigured()
    moment = time.monotonic()
    if _health is None or moment - _health[0] > _HEALTH_TTL_SECONDS:
        try:
            converter.check()
            _health = (moment, "")
        except PdfUnavailable as exc:
            _health = (moment, str(exc))
    return _health[1]


def pdf_mode() -> str:
    """gotenberg | none — может ли сервер делать PDF."""
    return "none" if pdf_error() else "gotenberg"


def pdf_unavailable_detail(how: str) -> str:
    """Текст для пользователя, когда PDF собрать не удалось: чем заменить и что проверить."""
    return (f"PDF на сервере собрать не удалось: {how} "
            "Проверьте контейнер gotenberg и адрес GOTENBERG_URL. "
            "Без PDF работают «Печать» в браузере, DOCX и выгрузка Excel.")
