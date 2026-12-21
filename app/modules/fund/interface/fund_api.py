"""API версий фонда (спецификация stays-fund-versions §4, §6): снимок на дату, черновик, файл фонда,
справочники флагов и видов категорий.

Чтение — тем, кто видит шахматку (READ), запись — правом stays.setup. Каждая запись черновика
несёт draft_id и rev (оптимистичная блокировка: 409 при расхождении) и возвращает новый rev. Публикация и
удаление версии, начальная загрузка — в модуле stays: они знают о бронях.

Правила — в прикладном слое: ``fund_screen`` (чтение), ``fund_draft_edit`` (черновик, загрузка
файла), ``fund_dictionaries`` (флаги и виды). Роутер разбирает запрос и проверяет право.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.errors import Forbidden
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut
from app.core.time import local_date
from app.core.uploads import read_upload
from app.modules.fund.application.fund import draft_store

from ..application import fund_dictionaries, fund_draft_edit, fund_screen, fund_series, fund_xlsx
from ..application.fund_forms import (
    ArchiveIn,
    DraftCategoryIn,
    DraftGroupIn,
    DraftIn,
    DraftMoveIn,
    DraftUnitIn,
    FlagGroupIn,
    FlagIn,
    FlagValueIn,
    KindIn,
    MergeIn,
    SplitIn,
)
from ..ports.read import FundReader
from .schemas import (
    DraftEntityOut,
    DraftMovedOut,
    DraftOpenedOut,
    DraftRevOut,
    DraftSplitOut,
    FundDiffOut,
    FundImportOut,
    FundImportPreviewOut,
    FundSnapshotOut,
    FundVersionRowOut,
    IdOut,
)

_fund_reader: Callable[[Session], FundReader]


def set_fund_reader(factory: Callable[[Session], FundReader]) -> None:
    global _fund_reader
    _fund_reader = factory


router = APIRouter(prefix="/api/stays", tags=["stays"])
# чтение — тем, кто видит шахматку; батлеру (stays.mine) — ради определений полей: данных гостей здесь нет
READ = require_perm("stays.view", "stays.occupancy", "stays.setup", "stays.mine")
SNAPSHOT_READ = require_perm("stays.view", "stays.occupancy", "stays.setup", "stays.mine",
                             "stays.guests", "stays.edit", "stays.mine_guest_edit")
SETUP = require_perm("stays.setup")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# ── чтение ───────────────────────────────────────────────────────────────────


@router.get("/fund/snapshot", response_model=FundSnapshotOut)
def get_snapshot(date: dt.date | None = None, version_id: int | None = None,
                 principal: Principal = Depends(SNAPSHOT_READ), db: Session = Depends(get_db)):
    board_read = {"stays.view", "stays.occupancy", "stays.setup", "stays.mine"}
    if not board_read.intersection(principal.gate_permissions) and (
            version_id is not None or (date is not None and date != local_date())):
        raise Forbidden("Для профиля гостя доступен только текущий фонд")
    return fund_screen.snapshot(_fund_reader(db), date, version_id)


@router.get("/fund/versions", response_model=list[FundVersionRowOut])
def list_versions(principal: Principal = Depends(READ), db: Session = Depends(get_db)):
    return fund_screen.versions(_fund_reader(db))


@router.get("/fund/draft/diff", response_model=FundDiffOut)
def draft_diff(principal: Principal = Depends(READ), db: Session = Depends(get_db)):
    return fund_screen.draft_diff(_fund_reader(db))


# ── запись черновика ─────────────────────────────────────────────────────────


@router.post("/fund/draft", response_model=DraftOpenedOut)
def open_draft(payload: DraftIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_draft_edit.open_draft(draft_store(db), principal, payload)


@router.patch("/fund/draft", response_model=DraftMovedOut)
def move_draft(payload: DraftMoveIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_draft_edit.move_draft(draft_store(db), principal, payload)


@router.post("/fund/draft/categories", response_model=DraftEntityOut)
def create_category(payload: DraftCategoryIn, principal: Principal = Depends(SETUP),
                    db: Session = Depends(get_db)):
    return fund_draft_edit.save_category(draft_store(db), principal, payload, None)


@router.put("/fund/draft/categories/{cid}", response_model=DraftEntityOut)
def update_category(cid: int, payload: DraftCategoryIn, principal: Principal = Depends(SETUP),
                    db: Session = Depends(get_db)):
    return fund_draft_edit.save_category(draft_store(db), principal, payload, cid)


@router.delete("/fund/draft/categories/{cid}", response_model=DraftRevOut)
def remove_category(cid: int, draft_id: int = Query(gt=0), rev: int = Query(gt=0),
                    principal: Principal = Depends(SETUP),
                    db: Session = Depends(get_db)):
    return fund_draft_edit.retire_category(draft_store(db), principal, draft_id, rev, cid)


@router.post("/fund/draft/groups", response_model=DraftEntityOut)
def create_group(payload: DraftGroupIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_draft_edit.save_group(draft_store(db), principal, payload, None)


@router.put("/fund/draft/groups/{gid}", response_model=DraftEntityOut)
def update_group(gid: int, payload: DraftGroupIn, principal: Principal = Depends(SETUP),
                 db: Session = Depends(get_db)):
    return fund_draft_edit.save_group(draft_store(db), principal, payload, gid)


@router.delete("/fund/draft/groups/{gid}", response_model=DraftRevOut)
def remove_group(gid: int, draft_id: int = Query(gt=0), rev: int = Query(gt=0),
                    principal: Principal = Depends(SETUP),
                 db: Session = Depends(get_db)):
    return fund_draft_edit.retire_group(draft_store(db), principal, draft_id, rev, gid)


@router.post("/fund/draft/series", response_model=DraftSplitOut)
def create_series(payload: fund_series.SeriesIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_series.create_series(draft_store(db), principal, payload)


@router.put("/fund/draft/assign-features", response_model=DraftRevOut)
def assign_features(payload: fund_series.AssignmentIn, principal: Principal = Depends(SETUP),
                    db: Session = Depends(get_db)):
    return fund_series.assign_features(draft_store(db), principal, payload)


@router.post("/fund/draft/units", response_model=DraftEntityOut)
def create_unit(payload: DraftUnitIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_draft_edit.save_unit(draft_store(db), principal, payload, None)


@router.put("/fund/draft/units/{uid}", response_model=DraftEntityOut)
def update_unit(uid: int, payload: DraftUnitIn, principal: Principal = Depends(SETUP),
                db: Session = Depends(get_db)):
    return fund_draft_edit.save_unit(draft_store(db), principal, payload, uid)


@router.delete("/fund/draft/units/{uid}", response_model=DraftRevOut)
def remove_unit(uid: int, draft_id: int = Query(gt=0), rev: int = Query(gt=0),
                    principal: Principal = Depends(SETUP),
                db: Session = Depends(get_db)):
    return fund_draft_edit.retire_unit(draft_store(db), principal, draft_id, rev, uid)


@router.post("/fund/draft/units/merge", response_model=DraftEntityOut)
def merge_units(payload: MergeIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_draft_edit.merge_units(draft_store(db), principal, payload)


@router.post("/fund/draft/units/{uid}/split", response_model=DraftSplitOut)
def split_unit(uid: int, payload: SplitIn, principal: Principal = Depends(SETUP),
               db: Session = Depends(get_db)):
    return fund_draft_edit.split_unit(draft_store(db), principal, uid, payload)


@router.put("/fund/draft/flags", response_model=DraftRevOut)
def put_draft_flags(payload: FlagValueIn, principal: Principal = Depends(SETUP),
                    db: Session = Depends(get_db)):
    return fund_draft_edit.set_flags(draft_store(db), principal, payload)


@router.get("/fund/export", response_class=Response, responses={200: {"content": {XLSX: {}}}})
def export_fund(date: dt.date, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    """Фонд на дату файлом Excel — он же образец для загрузки (§9.1)."""
    data, filename = fund_screen.export_file(_fund_reader(db), date)
    return Response(content=data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


_IMPORT_RESPONSES: dict[int | str, dict] = {
    409: {"model": ErrorOut, "description": "Черновик уже открыт или состояние фонда изменилось"},
    413: {"model": ErrorOut, "description": "Размер файла превышает допустимый"},
    422: {
        "description": "Некорректные поля запроса или ошибки файла фонда",
        "content": {"application/json": {"schema": {"anyOf": [
            {"$ref": "#/components/schemas/ValidationErrorOut"},
            {"type": "object", "required": ["errors"], "properties": {"errors": {"type": "array", "items": {
                "type": "object", "required": ["sheet", "row", "message"],
                "properties": {
                    "sheet": {"type": "string"}, "message": {"type": "string"},
                    "row": {"type": "integer", "description": "Номер строки или 0 для ошибки листа или файла целиком"},
                },
            }}}},
        ]}}},
    },
}


@router.post("/fund/import/preview", response_model=FundImportPreviewOut, responses=_IMPORT_RESPONSES)
def preview_import(valid_from: dt.date = Form(...), file: UploadFile = File(...),
                   principal: Principal = Depends(SETUP), db: Session = Depends(get_db)) -> dict:
    """Проверить Excel без создания черновика и изменения справочников."""
    return fund_draft_edit.preview_import(draft_store(db), valid_from, read_upload(file, fund_xlsx.MAX_FILE_BYTES))


@router.post("/fund/import", response_model=FundImportOut, responses={
    **_IMPORT_RESPONSES,
    412: {"model": ErrorOut, "description": "Файл, дата или фонд изменились после проверки Excel"},
})
def import_fund(valid_from: dt.date = Form(...), file: UploadFile = File(...),
                preview_token: str | None = Form(None, description="Значение из /fund/import/preview. "
                                                 "При пропуске — прямой импорт без сверки с предпросмотром."),
                principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    """«Загрузить как черновик с даты» (§9.3). Ошибки файла — 422 {errors: [{sheet, row, message}]},
    и тогда не остаётся ничего, даже черновика."""
    return fund_draft_edit.import_file(
        draft_store(db), principal, valid_from, file.filename, read_upload(file, fund_xlsx.MAX_FILE_BYTES), preview_token,
    )


@router.post("/fund/flag-groups", response_model=IdOut)
def create_flag_group(payload: FlagGroupIn, principal: Principal = Depends(SETUP),
                      db: Session = Depends(get_db)) -> dict:
    return fund_dictionaries.save_flag_group(draft_store(db), principal, payload, None)


@router.put("/fund/flag-groups/{gid}", response_model=IdOut)
def update_flag_group(gid: int, payload: FlagGroupIn, principal: Principal = Depends(SETUP),
                      db: Session = Depends(get_db)) -> dict:
    return fund_dictionaries.save_flag_group(draft_store(db), principal, payload, gid)


@router.delete("/fund/flag-groups/{gid}", response_model=IdOut)
def remove_flag_group(gid: int, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)) -> dict:
    return fund_dictionaries.delete_flag_group(draft_store(db), principal, gid)


@router.post("/fund/flags", response_model=IdOut)
def create_flag(payload: FlagIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_dictionaries.save_flag(draft_store(db), principal, payload, None)


@router.put("/fund/flags/{fid}", response_model=IdOut)
def update_flag(fid: int, payload: FlagIn, principal: Principal = Depends(SETUP),
                db: Session = Depends(get_db)):
    return fund_dictionaries.save_flag(draft_store(db), principal, payload, fid)


@router.put("/fund/flags/{fid}/archive", response_model=IdOut)
def archive_flag(fid: int, payload: ArchiveIn, principal: Principal = Depends(SETUP),
                 db: Session = Depends(get_db)):
    return fund_dictionaries.archive_flag(draft_store(db), principal, fid, payload.archived)


@router.delete("/fund/flags/{fid}", response_model=IdOut)
def remove_flag(fid: int, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_dictionaries.delete_flag(draft_store(db), principal, fid)


# ── справочник видов категорий (вне черновика) ───────────────────────────────


@router.post("/fund/kinds", response_model=IdOut)
def create_kind(payload: KindIn, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_dictionaries.save_kind(draft_store(db), principal, payload, None)


@router.put("/fund/kinds/{kid}", response_model=IdOut)
def update_kind(kid: int, payload: KindIn, principal: Principal = Depends(SETUP),
                db: Session = Depends(get_db)):
    return fund_dictionaries.save_kind(draft_store(db), principal, payload, kid)


@router.put("/fund/kinds/{kid}/archive", response_model=IdOut)
def archive_kind(kid: int, payload: ArchiveIn, principal: Principal = Depends(SETUP),
                 db: Session = Depends(get_db)):
    return fund_dictionaries.archive_kind(draft_store(db), principal, kid, payload.archived)


@router.delete("/fund/kinds/{kid}", response_model=IdOut)
def remove_kind(kid: int, principal: Principal = Depends(SETUP), db: Session = Depends(get_db)):
    return fund_dictionaries.delete_kind(draft_store(db), principal, kid)
