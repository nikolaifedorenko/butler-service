"""Контракты форматов, хранилища бланков и преобразования PDF."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol

from ..domain.chessboard import Chessboard
from ..domain.documents import Document
from ..domain.tables import Sheet


class PdfUnavailable(Exception):
    """Сервис PDF не смог собрать документ; текст понятен пользователю и попадает в ответ API."""


class PdfConverter(Protocol):
    def convert(self, docx: bytes, filename: str) -> bytes:
        """PDF из DOCX. Бросает PdfUnavailable."""

    def check(self) -> None:
        """Сервис отвечает. Бросает PdfUnavailable."""


class TemplateStore[Reference](Protocol):
    def template_path(self, name: str) -> Reference | None: ...
    def read_template(self, name: str) -> AbstractContextManager[Reference | None]: ...
    def edit_template(self, name: str) -> AbstractContextManager[None]: ...
    def save_template(self, name: str, data: bytes, validate: Callable[[bytes], None]) -> Reference: ...
    def delete_template(self, name: str) -> bool: ...


class DocumentCodec[Reference](Protocol):
    def write(self, spec: Document) -> bytes: ...
    def check_template(self, data: bytes) -> None: ...
    def placeholders(self, path: Reference) -> set[str]: ...
    def fill(self, template: Reference | None, values: dict, fallback_text: str) -> bytes: ...


class Reader(Protocol):
    sheets: list[str]

    def rows(self, sheet: str, *, max_col: int | None = None, max_row: int | None = None) -> Iterator[tuple]: ...
    def close(self) -> None: ...
    def __enter__(self) -> Reader: ...
    def __exit__(self, *exc: object) -> None: ...


class WorkbookCodec(Protocol):
    def write(self, sheets: Iterable[Sheet]) -> bytes: ...
    def open_reader(self, data: bytes, *, max_bytes: int, max_unpacked_bytes: int) -> Reader: ...


class BoardWriter(Protocol):
    def __call__(self, workbook: Chessboard, *, include_notes: bool = True) -> tuple[bytes, dict[str, str]]: ...


type CsvWriter = Callable[[Sequence[str], Iterable[Sequence[Any]]], bytes]
type BoardPdf = Callable[[bytes, dict[str, str]], bytes]
type PdfFactory = Callable[[], PdfConverter | None]
