"""Временные вложения HTTP-запроса до переноса в хранилище."""
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import UploadFile
from sqlalchemy.orm import Session

from .media import max_upload_bytes, read_upload_streaming
from .media_types import UploadRef


@contextmanager
def staged_attachment(db: Session, file: UploadFile) -> Iterator[UploadRef]:
    """Лимит в байтах берём в сессии запроса. Обязательный файл проверит сценарий."""
    ref = read_upload_streaming(file, max_upload_bytes(db))
    try:
        yield ref
    finally:
        ref.discard()


@contextmanager
def optional_attachment(db: Session, file: UploadFile | None) -> Iterator[list[UploadRef]]:
    """Для возврата и проверки кара пустое поле равнозначно отсутствующему."""
    if file is None:
        yield []
        return
    with staged_attachment(db, file) as ref:
        if ref.size:
            yield [ref]
            return
    yield []
