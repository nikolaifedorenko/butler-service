"""Доступ к бланкам через публичный интерфейс обмена документами."""
from contextlib import AbstractContextManager
from pathlib import Path

from app.modules.exchange.application import documents

from ..domain.codes import CODE_RE
from ..ports.statements import TemplateInfo


def _info(path: Path) -> TemplateInfo:
    return TemplateInfo(path.name, path.stat().st_size, sorted(documents.template_placeholders(path)))


class DocumentFiles:
    def edit(self, code: str) -> AbstractContextManager[None]:
        return documents.edit_template(code)

    def info(self, code: str) -> TemplateInfo | None:
        with documents.read_template(code) as path:
            return _info(path) if path is not None else None

    def save(self, code: str, data: bytes) -> TemplateInfo:
        if not CODE_RE.match(code or ""):
            raise ValueError(f"Некорректный код вида заявления: {code!r}")
        return _info(documents.save_template(code, data))

    def delete(self, code: str) -> bool:
        return documents.delete_template(code)

    def fill(self, code: str, values: dict, fallback: str) -> bytes:
        return documents.fill_template(code, values, fallback)
