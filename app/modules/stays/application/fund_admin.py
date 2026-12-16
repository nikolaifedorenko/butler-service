"""Начальная загрузка фонда («заменить всё»), копии и переключатель «в эксплуатации» (§9.3).

Операции правом ``stays.reset``. Ошибки файла — ``FundFileError`` (422 со списком ошибок),
и тогда ничего не удалено.
"""
from __future__ import annotations

from app.core.errors import NotFound
from app.core.operation import Commit
from app.core.principal import Principal
from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application import fund_xlsx as fx

from . import fund_reset as fr
from .context import booking_resources, transactional
from .previewed import discarded


def reset_preview(db: Commit, data: bytes) -> dict:
    """Что будет удалено и загружено, предупреждения и отпечаток данных, файла и плана; ничего не меняет."""
    parsed, errors = fx.parse_fund(data)
    if parsed is None:
        raise fd.FundFileError(errors)
    return discarded(booking_resources(db), lambda: fr.preview(db, parsed, data))


@transactional
def reset(db: Commit, principal: Principal, data: bytes, filename: str | None, confirm: str,
          fingerprint: str) -> dict:
    """Замена: нужны ``confirm`` = «ЗАМЕНИТЬ» (иначе 422) и отпечаток предпросмотра (данные, файл или план
    изменились — 409). Пока «в эксплуатации» — 409. Ответ — имя копии и адрес её скачивания."""
    parsed, errors = fx.parse_fund(data)
    if parsed is None:
        raise fd.FundFileError(errors)
    out = fr.initial_load(db, parsed, principal, fr.parse_fingerprint(fingerprint),
                          confirm=confirm, workbook=data, filename=filename or "")
    return {**out, "backup_url": f"/api/stays/fund/backups/{out['backup']}"}


@transactional
def backup_file(db: Commit, principal: Principal, name: str) -> str:
    """Копия перед начальной загрузкой: имя строго stays-YYYYMMDD-HHMMSS.xlsx, без путей. В
    копии персональные данные гостей — скачивание попадает в журнал аудита."""
    path = fr.backup_path(name)
    if path is None:
        raise NotFound("Копии нет")
    booking_resources(db).store.audit(principal, "stays_reset", f"backup:{name}", {"download": True})
    return path


@transactional
def set_in_production(db: Commit, principal: Principal, value: bool) -> dict:
    """Переключатель «Шахматка в эксплуатации»: включён — начальной загрузки нет."""
    return {"in_production": fr.set_in_production(db, principal, value)}
