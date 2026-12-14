"""Чтение сетки и запись Графика в сессии текущей операции Табеля."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from sqlalchemy import select

from app.core.auth import Principal
from app.core.db import lock_employee
from app.core.permissions import principal_permissions
from app.modules.people.application import Employee, EmploymentPeriod

from ..ports import grid
from ..ports.screens import Colors
from .orm import BlockAssignment, ScheduleAbsence, ScheduleShift, ShiftType, TabelDay
from .sql_screens import color_lookups
from .sql_tabel import SqlTabelStore


class SqlGridStore(SqlTabelStore):
    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def colors(self) -> Colors:
        return color_lookups(self.db)

    def employees(self, ids: set[int] | None, for_update: bool) -> Sequence[Employee]:
        q = select(Employee).where(Employee.deleted_at.is_(None))
        if ids is not None:
            q = q.where(Employee.id.in_(ids))
        if for_update:
            q = q.order_by(Employee.id).with_for_update().execution_options(populate_existing=True)
        return self.db.scalars(q).all()

    def periods(self, ids: list[int]) -> Sequence[EmploymentPeriod]:
        return self.db.scalars(select(EmploymentPeriod).where(EmploymentPeriod.employee_id.in_(ids))).all() if ids else []

    def shifts(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> Sequence[ScheduleShift]:
        query = select(ScheduleShift).where(ScheduleShift.employee_id.in_(ids),
            ScheduleShift.start_utc < hi, ScheduleShift.end_utc > lo).order_by(ScheduleShift.start_utc)
        return self.db.scalars(query).all() if ids else []

    def absences(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> Sequence[ScheduleAbsence]:
        query = select(ScheduleAbsence).where(ScheduleAbsence.employee_id.in_(ids),
            ScheduleAbsence.start_utc < hi, ScheduleAbsence.end_utc > lo).order_by(ScheduleAbsence.start_utc)
        return self.db.scalars(query).all() if ids else []

    def cells(self, ids: list[int], first: dt.date, last: dt.date) -> dict[tuple[int, dt.date], TabelDay]:
        return {(r.employee_id, r.date): r for r in self.db.scalars(select(TabelDay).where(
            TabelDay.employee_id.in_(ids), TabelDay.date >= first, TabelDay.date <= last))} if ids else {}

    def blocks(self, ids: list[int], last: dt.date) -> Sequence[BlockAssignment]:
        return self.db.scalars(select(BlockAssignment).where(
            BlockAssignment.employee_id.in_(ids), BlockAssignment.start_date <= last)).all() if ids else []

    def kinds(self, ids: set[int]) -> dict[int, ShiftType]:
        return {k.id: k for k in self.db.scalars(select(ShiftType).where(ShiftType.id.in_(ids)))}

    def kind(self, kind_id: int) -> ShiftType | None:
        return self.db.get(ShiftType, kind_id)

    def lock(self, employee_id: int) -> None:
        lock_employee(self.db, employee_id)

    def employee_exists(self, employee_id: int) -> bool:
        return self.db.get(Employee, employee_id) is not None

    def manual_shifts(self, employee_id: int, day: dt.date) -> Sequence[ScheduleShift]:
        # Порядок id совпадает с порядком вставки, в том числе для интервалов вне хронологии.
        return self.db.scalars(select(ScheduleShift).where(
            ScheduleShift.employee_id == employee_id, ScheduleShift.date == day,
            ScheduleShift.source == "manual").order_by(ScheduleShift.id)).all()

    def absence_owner(self, absence_id: int) -> int | None:
        return self.db.scalar(select(ScheduleAbsence.employee_id).where(ScheduleAbsence.id == absence_id))

    def absence(self, absence_id: int, *, refresh: bool = False) -> ScheduleAbsence | None:
        return self.db.get(ScheduleAbsence, absence_id, populate_existing=refresh)

    def cell(self, employee_id: int, day: dt.date) -> TabelDay | None:
        return self.db.scalar(select(TabelDay).where(TabelDay.employee_id == employee_id, TabelDay.date == day))

    def clear_shifts(self, employee_id: int, first: dt.date, last: dt.date) -> int:
        manual = self.db.scalars(select(ScheduleShift).where(
            ScheduleShift.employee_id == employee_id, ScheduleShift.source == "manual",
            ScheduleShift.date >= first, ScheduleShift.date <= last)).all()
        for row in manual:
            self.db.delete(row)
        return len(manual)

    def remove_absence(self, row: grid.ScheduleAbsence) -> None:
        self.db.delete(row)
