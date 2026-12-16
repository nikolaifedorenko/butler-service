"""Бланки на общем томе. Блокировка и откат действуют до завершения внешней транзакции."""
from __future__ import annotations

import fcntl
import logging
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from app.core.media import BASE_DIR

# templates/ в корне проекта — том в compose: бланки переживают пересборку образа
TEMPLATES_DIR = BASE_DIR / "templates"
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
log = logging.getLogger(__name__)


def _template_file(name: str) -> Path:
    if not _NAME_RE.match(name or ""):      # имя файла строится из имени шаблона
        raise ValueError(f"Некорректное имя шаблона: {name!r}")
    return TEMPLATES_DIR / f"{name}.docx"


def template_path(name: str) -> Path | None:
    """Файл загруженного шаблона или None."""
    p = TEMPLATES_DIR / f"{name}.docx"
    return p if p.exists() else None


@contextmanager
def _template_lock(mode: int) -> Iterator[None]:
    # Блокировка каталога общая для процессов, работающих с одним томом.
    fd = os.open(TEMPLATES_DIR, os.O_RDONLY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


@contextmanager
def read_template(name: str) -> Iterator[Path | None]:
    """Удерживать файл неизменным на время чтения."""
    with _template_lock(fcntl.LOCK_SH):
        yield template_path(name)


def _discard_previous(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Не удалось удалить резервный файл бланка %s", path, exc_info=True)


@contextmanager
def edit_template(name: str) -> Iterator[None]:
    """Удерживать прежний бланк до завершения внешней транзакции."""
    path = _template_file(name)
    with _template_lock(fcntl.LOCK_EX):
        previous = None
        if path.exists():
            previous = path.with_name(f".{path.name}-{uuid4().hex}.previous")
            previous.hardlink_to(path)
        try:
            yield
        except BaseException:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                previous.replace(path)
                _discard_previous(previous)
            raise
        else:
            if previous is not None:
                _discard_previous(previous)


def save_template(name: str, data: bytes, validate: Callable[[bytes], None]) -> Path:
    """Сохранить шаблон. ValueError — имя недопустимо или файл не DOCX."""
    path = _template_file(name)
    validate(data)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}-",
                                         suffix=".tmp", delete=False) as output:
            staged = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        staged.replace(path)
        staged = None    # файл на месте — в finally не трогаем (инвариант: replace либо бросил)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    return path


def delete_template(name: str) -> bool:
    p = template_path(name)
    if p:
        p.unlink()
        return True
    return False
