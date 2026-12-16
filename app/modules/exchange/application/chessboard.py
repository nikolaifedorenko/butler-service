"""Публичный формат книги шахматки и её печатный PDF."""
from __future__ import annotations

from ..domain.chessboard import Band as Band
from ..domain.chessboard import Chessboard as Chessboard
from ..domain.chessboard import Fields as Fields
from ..domain.chessboard import Room as Room
from ..domain.chessboard import Value as Value
from ..ports import BoardPdf, BoardWriter
from ..ports import PdfUnavailable as PdfUnavailable

_writer: BoardWriter
_pdf: BoardPdf


def configure(writer: BoardWriter, pdf: BoardPdf) -> None:
    global _writer, _pdf
    _writer, _pdf = writer, pdf


def write(workbook: Chessboard, *, include_notes: bool = True) -> tuple[bytes, dict[str, str]]:
    return _writer(workbook, include_notes=include_notes)


def to_pdf(content: bytes, notes: dict[str, str]) -> bytes:
    return _pdf(content, notes)
