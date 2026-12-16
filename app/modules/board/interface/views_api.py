"""API видов «Шахматки» (§6): шахматка объектов, карточки брони и гостя, лента изменений.
Уровень видимости персональных данных определяется правами (§8).

Правила — в прикладном слое: ``application/view_screen.py``. Роутер разбирает запрос и проверяет право.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut, ValidationErrorOut
from app.modules.stays.application.view_filters import fund_filter_dims

from ..application import chessboard_export, view_screen, views
from . import readers
from .schemas import GuestFullCardOut, ReservationCardOut, ReservationHistoryOut, UnitsBoardOut

router = APIRouter(prefix="/api/stays", tags=["stays"])
SEE = require_perm("stays.view", "stays.occupancy")


def fund_filters(request: Request, group_ids: list[int] = Query(default=[]),
                 category_ids: list[int] = Query(default=[]), flag_ids: list[int] = Query(default=[]),
                 kind_ids: list[int] = Query(default=[]), floor: str | None = None) -> dict:
    """Измерения фонда (§7) — повторяющиеся параметры; прежние одиночные — 422."""
    return fund_filter_dims(request.query_params, group_ids, category_ids, flag_ids, kind_ids, floor)


def board_filters(dims: dict = Depends(fund_filters), escorted: bool = False, special: bool = False,
                  vip_code_ids: list[int] = Query(default=[]), employee_id: int | None = None,
                  q: str = "") -> views.BoardFilters:
    return views.BoardFilters(**dims, escorted_only=escorted, special=special, vip_code_ids=tuple(vip_code_ids),
                              employee_id=employee_id, q=q)


@router.get("/board/units", response_model=UnitsBoardOut, response_model_exclude_unset=True)
def board_units(first: dt.date, last: dt.date, filters: views.BoardFilters = Depends(board_filters),
                principal: Principal = Depends(SEE), db: Session = Depends(get_db)):
    return view_screen.units_board(readers.views(db), principal, first, last, filters)


_EXPORT_TYPES = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


@router.get("/board/units/export", response_class=Response, responses={
    200: {
        "content": {media: {"schema": {"type": "string", "format": "binary"}} for media in _EXPORT_TYPES.values()},
        "headers": {
            "Content-Disposition": {"schema": {"type": "string"}, "description": "Имя файла для скачивания"},
            "Cache-Control": {"schema": {"type": "string", "const": "no-store"}},
            "X-Butler-Auth-Context": {"schema": {"type": "string"}, "description": "Контекст сессии для проверки перед печатью"},
        },
    },
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет прав на просмотр шахматки или загрузки"},
    422: {"model": ValidationErrorOut, "description": "Некорректные параметры или неполный месяц"},
    502: {"model": ErrorOut, "description": "Не удалось сформировать PDF, доступна выгрузка XLSX"},
})
def export_board(first: dt.date, last: dt.date, format: Literal["xlsx", "pdf"] = "xlsx", for_print: bool = False,
                 filters: views.BoardFilters = Depends(board_filters),
                 principal: Principal = Depends(SEE), db: Session = Depends(get_db)):
    content = chessboard_export.export_view(readers.view_export(db), principal, first, last, filters, format, for_print=for_print)
    filename = f"shakhmatka_{first:%Y-%m}.{format}"
    return Response(content, media_type=_EXPORT_TYPES[format], headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store",
        "X-Butler-Auth-Context": principal.auth_context or "",
    })


@router.get("/reservations/{rid}/card", response_model=ReservationCardOut)
def reservation_card(rid: int, principal: Principal = Depends(require_perm("stays.view")),
                     db: Session = Depends(get_db)):
    return view_screen.reservation_card(readers.views(db), principal, rid)


@router.get("/reservations/{rid}/history", response_model=list[ReservationHistoryOut])
def reservation_history(rid: int, principal: Principal = Depends(require_perm("stays.view")),
                        db: Session = Depends(get_db)):
    return view_screen.reservation_history(readers.views(db), principal, rid)


@router.get("/guests/{gid}/card", response_model=GuestFullCardOut)
def guest_card(gid: int, principal: Principal = Depends(require_perm("stays.guests", "stays.mine", "stays.mine_guest_edit")),
               db: Session = Depends(get_db)):
    """Карточка гостя целиком (с историей проживаний): stays.guests — любого, stays.mine — своего."""
    return view_screen.guest_card(readers.guests(db), principal, gid)
