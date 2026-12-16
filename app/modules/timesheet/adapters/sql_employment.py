"""EmploymentPort поверх employment_periods (v7/R23, v7.1/R38).

employment() возвращает интервал трудоустройства, пересекающий запрошенный период;
если пересечения нет — интервал, дающий пустое пересечение (application отклоняет
период типизированной ошибкой, R35). active_employees(on_day) — батч одним запросом
популяции доски: трудоустроенные на день (уволенные с незакрытой сессией не попадают)."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.application import board_visible, calculation_interval, legacy_period
from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.people.ports.employment import Period as WorkPeriod

from ..domain.types.entities import Employment, Period
from ._db import emp_pk


class SqlEmploymentAdapter:
    def __init__(self, db: Session):
        self.db = db
        self._pre: dict[int, list[WorkPeriod]] = {}

    def prefetch(self, employee_ids: Sequence[str]) -> None:
        """Периоды трудоустройства многих сотрудников одним запросом (PERF-02)."""
        pks = [emp_pk(e) for e in employee_ids]
        self._pre = {pk: [] for pk in pks}
        for r in self.db.scalars(select(EmploymentPeriod).where(
                EmploymentPeriod.employee_id.in_(pks)).order_by(EmploymentPeriod.start_date)):
            self._pre[r.employee_id].append(r)

    def _rows(self, emp: int) -> list[WorkPeriod]:
        rows = self._pre.get(emp) or list(self.db.scalars(select(EmploymentPeriod).where(
            EmploymentPeriod.employee_id == emp).order_by(EmploymentPeriod.start_date)))
        if rows:
            return rows
        employee = self.db.get(Employee, emp)
        if employee is None:
            return []
        return [legacy_period(employee)]

    def employment(self, employee_id: str, period: Period) -> Employment:
        emp = emp_pk(employee_id)
        rows = self._rows(emp)
        if not rows:
            employee = self.db.get(Employee, emp)
            if employee is not None and employee.active and employee.deleted_at is None:
                return Employment(dt.date(1900, 1, 1), None)      # бессрочно трудоустроен
            return Employment(period.end + dt.timedelta(days=1), None)  # ∅-пересечение (R35)
        interval = calculation_interval([(r.start_date, r.end_date) for r in rows], period.start, period.end)
        return Employment(*interval)

    def active_employees(self, on_day: dt.date) -> list[str]:
        q = (select(Employee.id, Employee.active, Employee.dismissed_at,
                    EmploymentPeriod.start_date, EmploymentPeriod.end_date)
             .outerjoin(EmploymentPeriod, EmploymentPeriod.employee_id == Employee.id)
             .where(Employee.deleted_at.is_(None))
             .order_by(Employee.id))
        cards: dict[int, tuple[bool, dt.date | None]] = {}
        periods: dict[int, list[tuple[dt.date, dt.date | None]]] = {}
        for employee_id, status, dismissed, start, end in self.db.execute(q):
            cards[employee_id] = status, dismissed
            if start is not None:
                periods.setdefault(employee_id, []).append((start, end))
        return [str(pk) for pk, (status, dismissed) in cards.items()
                if board_visible(status, dismissed, periods.get(pk, []), on_day)]
