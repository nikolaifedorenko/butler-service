"""API броней (§3.3, §4.7, §9): документ брони, статусы с no-show, группы совместного
проживания. Каждая операция пересчитывает распределение по объектам и пишет журнал
«было → стало»; устаревшая версия брони — 409.

Правила — в прикладном слое: ``application/reservation_edit.py``. Роутер разбирает запрос и
проверяет право эндпоинта.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut, Ok
from app.modules.stays.application.context import booking_resources

from ..adapters.duty_timesheet import TimesheetDuty
from ..adapters.edit_lease import SqlEditLeaseStore
from ..adapters.reservation_groups import SqlGroupStore
from ..adapters.reservation_status import SqlStatusRosterStore
from ..application import reservation_edit
from ..application.reservation_forms import EditLeaseIn, GroupIn, JoinIn, LeaveIn, ReservationIn, StatusIn
from ._ops import PREVIEW
from .schemas import (
    CohabitCandidateOut,
    EditLeaseGrantedOut,
    EditLeaseStatusOut,
    GroupJoinedOut,
    PreviewedOut,
    ReservationDocOut,
    StayGroupOut,
)

router = APIRouter(prefix="/api/stays", tags=["stays"])
EDIT = require_perm("stays.edit")
READ_OR_MINE = require_perm("stays.edit", "stays.mine", "stays.mine_res_edit")
EDIT_OR_MINE = require_perm("stays.edit", "stays.mine_res_edit")


@router.post("/reservations", response_model=PreviewedOut[ReservationDocOut])
def create_reservation(payload: ReservationIn, preview_flag: bool = PREVIEW,
                       principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return reservation_edit.create(booking_resources(db), principal, payload, leases=SqlEditLeaseStore(db),
                                   preview_only=preview_flag, duty=TimesheetDuty(db))


@router.get("/reservations/{rid}", response_model=ReservationDocOut)
def get_reservation(rid: int, principal: Principal = Depends(READ_OR_MINE), db: Session = Depends(get_db)):
    return reservation_edit.get(booking_resources(db), principal, rid)


@router.get("/reservations/{rid}/edit-lease", response_model=EditLeaseStatusOut)
def reservation_editor(rid: int, principal: Principal = Depends(EDIT_OR_MINE), db: Session = Depends(get_db)):
    return reservation_edit.editor(booking_resources(db), principal, rid, leases=SqlEditLeaseStore(db))


_EDIT_CONFLICT = {
    "description": "Бронь уже редактируют или срок редактирования истёк",
    "content": {"application/json": {"schema": {
        "type": "object",
        "required": ["detail"],
        "properties": {"detail": {
            "type": "object",
            "required": ["message", "edit_lease", "editor"],
            "properties": {
                "message": {"type": "string"},
                "edit_lease": {"type": "boolean", "const": True},
                "editor": {"type": ["string", "null"], "description": "Имя редактора или null после истечения срока"},
            },
        }},
    }}},
}


@router.post("/reservations/{rid}/edit-lease", response_model=EditLeaseGrantedOut, responses={409: _EDIT_CONFLICT})
def start_edit(rid: int, principal: Principal = Depends(EDIT_OR_MINE), db: Session = Depends(get_db)):
    return reservation_edit.start_edit(booking_resources(db), principal, rid, leases=SqlEditLeaseStore(db))


@router.put("/reservations/{rid}/edit-lease", response_model=Ok, responses={409: _EDIT_CONFLICT})
def renew_edit(rid: int, payload: EditLeaseIn, principal: Principal = Depends(EDIT_OR_MINE),
               db: Session = Depends(get_db)):
    reservation_edit.renew_edit(booking_resources(db), principal, rid, payload.token, leases=SqlEditLeaseStore(db))
    return Ok()


@router.delete("/reservations/{rid}/edit-lease", response_model=Ok)
def finish_edit(rid: int, payload: EditLeaseIn, principal: Principal = Depends(EDIT_OR_MINE),
                db: Session = Depends(get_db)):
    reservation_edit.finish_edit(booking_resources(db), principal, rid, payload.token, leases=SqlEditLeaseStore(db))
    return Ok()


@router.put("/reservations/{rid}", response_model=PreviewedOut[ReservationDocOut])
def update_reservation(rid: int, payload: ReservationIn, preview_flag: bool = PREVIEW,
                       principal: Principal = Depends(EDIT_OR_MINE), db: Session = Depends(get_db)):
    return reservation_edit.update(booking_resources(db), principal, rid, payload, leases=SqlEditLeaseStore(db),
                                   preview_only=preview_flag, duty=TimesheetDuty(db))


@router.post("/reservations/{rid}/status", response_model=PreviewedOut[ReservationDocOut])
def change_status(rid: int, payload: StatusIn, preview_flag: bool = PREVIEW,
                  principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return reservation_edit.change_status(booking_resources(db), principal, rid, payload, leases=SqlEditLeaseStore(db),
                                          roster=SqlStatusRosterStore(db), preview_only=preview_flag,
                                          duty=TimesheetDuty(db))


@router.get("/reservations/{rid}/cohabit", response_model=list[CohabitCandidateOut])
def cohabit(rid: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return reservation_edit.cohabit(booking_resources(db), rid)


@router.post("/groups/join", response_model=PreviewedOut[GroupJoinedOut])
def join_group(payload: JoinIn, preview_flag: bool = PREVIEW, principal: Principal = Depends(EDIT),
               db: Session = Depends(get_db)):
    """Совместное проживание (§3.3): брони — в одну группу, с предпросмотром размещения."""
    return reservation_edit.join_group(booking_resources(db), principal, payload, leases=SqlEditLeaseStore(db),
                                       groups=SqlGroupStore(db), preview_only=preview_flag, duty=TimesheetDuty(db))


@router.post("/groups/leave", response_model=PreviewedOut[ReservationDocOut])
def leave_group(payload: LeaveIn, preview_flag: bool = PREVIEW, principal: Principal = Depends(EDIT),
                db: Session = Depends(get_db)):
    return reservation_edit.leave_group(booking_resources(db), principal, payload, leases=SqlEditLeaseStore(db),
                                        groups=SqlGroupStore(db), preview_only=preview_flag, duty=TimesheetDuty(db))


@router.post("/groups", response_model=StayGroupOut, responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет права на правку шахматки или не пройдена проверка CSRF"},
})
def create_group(payload: GroupIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return reservation_edit.create_group(booking_resources(db), principal, payload, groups=SqlGroupStore(db))
