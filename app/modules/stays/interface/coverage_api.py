"""API покрытия батлерами (§4.2, §4.5, §5): шаблоны, правка по дням, подбор и подмена,
«добавить смену в График». Изменяющие маршруты — с предпросмотром (§4.6).

Правила — в прикладном слое: ``application/coverage_edit.py``. Роутер разбирает запрос и
проверяет право.
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut, Ok, ValidationErrorOut

from ..application import coverage_edit
from ..application.coverage_forms import AddShiftIn, DayIn, DaysIn, TemplateIn
from ._ops import PREVIEW, coverage
from .schemas import (
    CoverageCandidateOut,
    CoverageLineOut,
    CoverageWrittenOut,
    PreviewedOut,
    ReplacementRowOut,
)

router = APIRouter(prefix="/api/stays/coverage", tags=["stays"])
ASSIGN = require_perm("stays.assign")
READ_BOARD = require_perm("stays.assign", "stays.view")      # подбор кандидатов и замены — чтение


@router.post("/template", response_model=PreviewedOut[CoverageWrittenOut])
def template(payload: TemplateIn, preview_flag: bool = PREVIEW, principal: Principal = Depends(ASSIGN),
             db: Session = Depends(get_db)):
    return coverage_edit.template(coverage(db), principal, payload, preview_only=preview_flag)


@router.put("/day", response_model=PreviewedOut[CoverageLineOut])
def set_day(payload: DayIn, preview_flag: bool = PREVIEW, principal: Principal = Depends(ASSIGN),
            db: Session = Depends(get_db)):
    return coverage_edit.set_day(coverage(db), principal, payload, preview_only=preview_flag)


@router.put("/days", response_model=PreviewedOut[CoverageWrittenOut])
def set_days(payload: DaysIn, preview_flag: bool = PREVIEW, principal: Principal = Depends(ASSIGN),
             db: Session = Depends(get_db)):
    """Назначение по дням (§6 «по дням»): одна операция, один предпросмотр."""
    return coverage_edit.set_days(coverage(db), principal, payload, preview_only=preview_flag)


@router.delete("/{line_id}", response_model=PreviewedOut[Ok], responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет права на назначение батлеров или не пройдена проверка CSRF"},
    422: {"model": ValidationErrorOut, "description": "Строка покрытия не найдена или неверны параметры запроса"},
})
def remove_line(line_id: int, preview_flag: bool = PREVIEW, principal: Principal = Depends(ASSIGN),
                db: Session = Depends(get_db)):
    return coverage_edit.remove_line(coverage(db), principal, line_id, preview_only=preview_flag)


@router.get("/candidates", response_model=list[CoverageCandidateOut])
def get_candidates(day: dt.date, reservation_id: int | None = None, group_id: int | None = None,
                   guest_ids: str = "", principal: Principal = Depends(READ_BOARD), db: Session = Depends(get_db)):
    return coverage_edit.candidates(coverage(db), day, reservation_id, group_id, guest_ids)


@router.get("/replacements", response_model=list[ReplacementRowOut], responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет доступа к просмотру подмен"},
    422: {"model": ValidationErrorOut, "description": "Неверно указан период подмен"},
})
def get_replacements(first: dt.date, last: dt.date, principal: Principal = Depends(READ_BOARD),
                     db: Session = Depends(get_db)):
    return coverage_edit.replacements(coverage(db), first, last)


@router.post("/add-shift", response_model=Ok)
def add_shift(payload: AddShiftIn, principal: Principal = Depends(ASSIGN), db: Session = Depends(get_db)):
    """Смена Графика для батлера «вне смены»: два права, две записи журнала (§5)."""
    return coverage_edit.add_shift(coverage(db), principal, payload)
