"""API видов заявлений, фирменных бланков и формирования заявления.
Правила — в ``application/statements.py``."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, UploadFile
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal, current_principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ApiModel, ErrorOut, ValidationErrorOut
from app.modules.docs.ports.statements import StatementResources
from app.modules.exchange.application.documents import DOCX_MEDIA_TYPE

from ..application import statements
from ..application.print_page import PRINT_MEDIA_TYPE, PrintIn, print_page
from ..application.statements import KindIn, KindUpdate, RenderIn

_statement_resources: Callable[[Session], StatementResources]


def set_statement_resources(factory: Callable[[Session], StatementResources]) -> None:
    global _statement_resources
    _statement_resources = factory


router = APIRouter(prefix="/api/docs", tags=["docs"], responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет доступа к операции с документами"},
})
_KIND_MISSING = {"model": ErrorOut, "description": "Вид заявления не найден"}
_KIND_INVALID = {"model": ValidationErrorOut, "description": "Некорректные поля или вид заявления"}
_BINARY = {"schema": {"type": "string", "format": "binary"}}
_ATTACHMENT_HEADERS = {
    "Content-Disposition": {"schema": {"type": "string"}, "description": "Имя файла для скачивания"},
}

VIEW = require_perm("settings.view")
EDIT = require_perm("settings.edit")
_AUTH_CONTEXT_HEADER = "X-Butler-Auth-Context"


class KindTemplateOut(ApiModel):
    """Фирменный бланк вида."""

    uploaded: bool
    filename: str | None
    size: int
    placeholders: list[str]


class KindOut(ApiModel):
    id: int
    code: str
    name: str
    text: str
    builtin: bool
    active: bool
    sort_order: int
    template: KindTemplateOut


class KindsOut(ApiModel):
    kinds: list[KindOut]
    placeholders: Any               # справка по плейсхолдерам
    pdf_available: bool
    pdf: Any                        # чем сервер собирает PDF


class KindDeletedOut(ApiModel):
    ok: bool = True
    shifts_cleared: int


class TemplateUploadedOut(ApiModel):
    ok: bool = True
    type: str
    filename: str
    size: int
    placeholders: list[str]         # плейсхолдеры, найденные в бланке


class TemplateRemovedOut(ApiModel):
    ok: bool = True
    removed: bool


def _attachment(content: bytes, name: str, media_type: str) -> Response:
    return Response(content=content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/kinds", response_model=KindsOut)
def list_kinds(principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return statements.kinds_view(_statement_resources(db))


@router.post("/kinds", response_model=KindOut, responses={
    409: {"model": ErrorOut, "description": "Код вида заявления уже занят"},
    422: _KIND_INVALID,
})
def create_kind(payload: KindIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return statements.create_kind(_statement_resources(db), principal, payload)


@router.put("/kinds/{kind_id}", response_model=KindOut, responses={404: _KIND_MISSING, 422: _KIND_INVALID})
def update_kind(kind_id: int, payload: KindUpdate, principal: Principal = Depends(EDIT),
                db: Session = Depends(get_db)):
    return statements.update_kind(_statement_resources(db), principal, kind_id, payload)


@router.delete("/kinds/{kind_id}", response_model=KindDeletedOut, responses={404: _KIND_MISSING})
def delete_kind(kind_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Удалить вид заявления вместе с его бланком."""
    return {"shifts_cleared": statements.delete_kind(_statement_resources(db), principal, kind_id)}


@router.get("/sample", response_class=Response, responses={
    200: {"content": {DOCX_MEDIA_TYPE: _BINARY}, "headers": _ATTACHMENT_HEADERS},
    422: _KIND_INVALID,
})
def sample_template(type: str, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Образец бланка с плейсхолдерами."""
    content, name = statements.sample(_statement_resources(db), type)
    return _attachment(content, name, DOCX_MEDIA_TYPE)


@router.post("/templates", response_model=TemplateUploadedOut, responses={
    413: {"model": ErrorOut, "description": "Размер бланка превышает 5 МБ"},
    422: {"model": ValidationErrorOut, "description": "Некорректные поля, вид заявления или бланк"},
})
def upload_template(type: str, file: UploadFile, principal: Principal = Depends(EDIT),
                    db: Session = Depends(get_db)):
    """Загрузить фирменный бланк вида."""
    # читаем на байт больше лимита: превышение видно, а файл любого размера в память не попадает
    data = file.file.read(statements.TEMPLATE_MAX_BYTES + 1)
    return {"ok": True, **statements.upload_template(_statement_resources(db), principal, type, data, file.filename)}


@router.delete("/templates", response_model=TemplateRemovedOut, responses={422: _KIND_INVALID})
def remove_template(type: str, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return {"removed": statements.remove_template(_statement_resources(db), principal, type)}


@router.post("/render", response_class=Response, responses={
    200: {"content": {DOCX_MEDIA_TYPE: _BINARY, "application/pdf": _BINARY}, "headers": _ATTACHMENT_HEADERS},
    404: {"model": ErrorOut, "description": "Сотрудник не найден"},
    422: {"model": ValidationErrorOut, "description": "Некорректные поля, вид заявления или период"},
    501: {"model": ErrorOut, "description": "Не удалось собрать PDF, доступен DOCX"},
})
def render(payload: RenderIn, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Сформировать заявление сотрудника в DOCX или PDF."""
    return _attachment(*statements.render(_statement_resources(db), principal, payload))


# HTMLResponse распространяет text/html и на ошибки с model, хотя сервер отдаёт их в JSON.
_PRINT_ERROR = {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorOut"}}}


@router.post("/print", response_class=HTMLResponse, responses={
    401: {"content": _PRINT_ERROR, "description": "Требуется вход"},
    403: {"content": _PRINT_ERROR, "description": "Не пройдена проверка CSRF"},
    200: {"headers": {_AUTH_CONTEXT_HEADER: {"schema": {"type": "string"}}}},
})
def print_document(payload: PrintIn, principal: Principal = Depends(current_principal)):
    """Страница для печати: чистый HTML документ (заявления, график сменности).

    Не сохраняет состояние; право — как у входа: печать доступна каждой роли.
    Данные клиент собирает шаблонами lit-html (экранирование на месте), поэтому
    body/css вставляются как есть; заголовок экранируется сервером."""
    assert principal.auth_context is not None   # current_principal проверил сессию из cookie
    return Response(print_page(payload), media_type=PRINT_MEDIA_TYPE,
                    headers={_AUTH_CONTEXT_HEADER: principal.auth_context})
