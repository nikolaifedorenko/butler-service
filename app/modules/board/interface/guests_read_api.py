"""API чтения профилей гостей (§3.2, §4, §8): подбор с фамилиями — stays.view, карточка целиком и
раздел «Гости» — stays.guests, батлеру — свои гости (stays.mine). Запись профилей, связей и пожеланий —
в stays: она пересчитывает размещение.

Правила — в прикладном слое: ``application/guest_screen.py``. Роутер разбирает запрос и проверяет право.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut
from app.modules.guests.application.guest_schemas import GuestCardOut, GuestPrefOut  # noqa: F401
from app.modules.stays.application import guests_list, reservation_edit
from app.modules.stays.application.context import booking_resources

from ..application import guest_screen
from . import readers
from .schemas import FamilyOut, GuestPickOut, GuestStayOut, GuestTabOut, LinkedGuestsOut

router = APIRouter(prefix="/api/stays", tags=["stays"])


@router.get("/reservations/{rid}/linked-guests", response_model=LinkedGuestsOut)
def linked_guests(rid: int, principal: Principal = Depends(require_perm(*reservation_edit.EDIT_PERMISSIONS)),
                  db: Session = Depends(get_db)):
    """Действующие связи и родня для добавления в бронь. Прямая связь имеет приоритет.

    partial означает неполный результат из-за изменения данных при чтении.
    Недоступные по правам источники не влияют на этот признак.
    """
    return guest_screen.linked_guests(booking_resources(db), readers.guests(db), principal, rid)


@router.get("/guests", response_model=list[GuestPickOut], response_model_exclude_unset=True)
def list_guests(q: str = "", mine_only: bool = Query(False, alias="mine"), details: bool = False,
                principal: Principal = Depends(require_perm("stays.view", "stays.guests", "stays.mine_guest_edit")),
                db: Session = Depends(get_db)):
    """Подбор гостя; mine=1 — только свои гости батлера (редактор связей, часть 4 §3)."""
    if "stays.view" not in principal.gate_permissions and "stays.guests" not in principal.gate_permissions:
        mine_only = True
    return guest_screen.search(readers.guests(db), principal, q, mine_only, details=details)


@router.get("/guests/list", response_model=GuestTabOut)
def guests_tab(q: str = "", special: bool = False, vip_code_id: int | None = None,
               stayed_from: dt.date | None = None, stayed_to: dt.date | None = None,
               birthday_days: int | None = Query(None, ge=0, le=guests_list.MAX_BIRTHDAY_DAYS),
               sort: Literal["name", "special", "last_stay", "stays"] = "name", dir: Literal["asc", "desc"] = "asc",
               offset: int = Query(0, ge=0), limit: int = Query(guests_list.MAX_LIMIT, ge=1, le=guests_list.MAX_LIMIT),
               principal: Principal = Depends(require_perm("stays.guests")), db: Session = Depends(get_db)):
    """Раздел «Гости»: только полный уровень (stays.guests), остальным — 403."""
    return guest_screen.tab(readers.guests(db), principal, q=q, special=special, vip_code_id=vip_code_id,
                            stayed_from=stayed_from, stayed_to=stayed_to, birthday_days=birthday_days,
                            sort=sort, direction=dir, offset=offset, limit=limit)


@router.get("/guests/{gid}", response_model=GuestCardOut)
def get_guest(gid: int, principal: Principal = Depends(require_perm(*guest_screen.CARD_PERMISSIONS)),
              db: Session = Depends(get_db)):
    return guest_screen.get_card(readers.guests(db), principal, gid)


@router.get("/guests/{gid}/stays", response_model=list[GuestStayOut], responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет полного доступа к профилям гостей"},
    404: {"model": ErrorOut, "description": "Гость не найден"},
})
def guest_stays(gid: int, principal: Principal = Depends(require_perm("stays.guests")),
                db: Session = Depends(get_db)):
    """История проживаний гостя: все брони, где он жил, с объектами по фонду дня и батлерами."""
    return guest_screen.stays_of(readers.guests(db), principal, gid)


@router.get("/guests/{gid}/prefs", response_model=list[GuestPrefOut])
def guest_prefs(gid: int, principal: Principal = Depends(require_perm("stays.guests", "stays.mine", "stays.mine_guest_edit")),
                db: Session = Depends(get_db)):
    """Пожелания гостя к объекту (часть 2 §5): полный уровень или свой гость батлера."""
    return guest_screen.prefs(readers.guests(db), principal, gid)


@router.get("/guests/{gid}/family", response_model=FamilyOut)
def guest_family(gid: int, principal: Principal = Depends(require_perm(*guest_screen.FAMILY_PERMISSIONS)),
                 db: Session = Depends(get_db), focus_id: int | None = None):
    """Семейное дерево (§4): уровень «с фамилиями» и выше."""
    return guest_screen.family(readers.guests(db), principal, gid, focus_id=focus_id)


