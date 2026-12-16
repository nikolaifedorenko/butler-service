"""Сборка обмена файлами для сервера и фонового обработчика."""
from app.core.config import settings

from .adapters import chessboard as board_writer
from .adapters import csv_text, docx, templates, xlsx
from .adapters.gotenberg import GotenbergConverter
from .adapters.pdf_notes import compact_notes
from .application import chessboard, documents, tables
from .ports import PdfUnavailable


def _converter() -> GotenbergConverter | None:
    url = (settings.gotenberg_url or "").strip()
    return GotenbergConverter(url, settings.gotenberg_timeout_seconds) if url else None


def _board_pdf(content: bytes, notes: dict[str, str]) -> bytes:
    converter = _converter()
    if converter is None:
        raise PdfUnavailable("сервис PDF не настроен (задайте GOTENBERG_URL).")
    return compact_notes(converter.convert_workbook(content), notes)


def configure() -> None:
    templates.TEMPLATES_DIR.mkdir(exist_ok=True)
    documents.configure(templates, docx, _converter)
    tables.configure(xlsx, csv_text.write)
    chessboard.configure(board_writer.write, _board_pdf)
