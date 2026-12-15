"""Запросы истории блоков и индекс записей для диапазона дат."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.application import normalize_group
from app.modules.people.models import Employee

from ..ports.grid import PatternWorker
from .orm import BlockAssignment


class BlockIndex:
    """Записи блоков (block_assignments) в памяти: поиск без SQL.

    Зачем: сборка сетки графика и пересчёт диапазона спрашивают «в каком блоке
    сотрудник в эту дату» для КАЖДОЙ ячейки — это сотни однотипных запросов.
    Индекс загружает записи одним запросом (или строится из уже выбранных строк)
    и повторяет правило SQL: подходит запись со start_date <= date и
    (end_date is NULL или end_date >= date), берётся последняя по start_date.
    """

    def __init__(self, by_emp: dict[int, list[BlockAssignment]]):
        self._by_emp = by_emp

    @classmethod
    def load(cls, db: Session, emp_ids: list[int] | None = None) -> BlockIndex:
        if emp_ids is not None and not emp_ids:
            return cls({})
        stmt = select(BlockAssignment)
        if emp_ids is not None:
            stmt = stmt.where(BlockAssignment.employee_id.in_(emp_ids))
        return cls.from_assignments(db.scalars(stmt))

    @classmethod
    def from_assignments(cls, assignments: Iterable[BlockAssignment]) -> BlockIndex:
        by_emp: dict[int, list[BlockAssignment]] = {}
        for a in assignments:
            by_emp.setdefault(a.employee_id, []).append(a)
        return cls(by_emp)

    def for_date(self, emp_id: int, date: dt.date) -> BlockAssignment | None:
        best = None
        for a in self._by_emp.get(emp_id, ()):
            if a.start_date <= date and (a.end_date is None or a.end_date >= date):
                if best is None or a.start_date > best.start_date:
                    best = a
        return best


def assignment_for_date(db: Session, emp: PatternWorker, date: dt.date,
                        index: BlockIndex | None = None) -> BlockAssignment | None:
    if index is not None:
        return index.for_date(emp.id, date)
    return db.scalar(select(BlockAssignment).where(
        BlockAssignment.employee_id == emp.id,
        BlockAssignment.start_date <= date,
        (BlockAssignment.end_date.is_(None)) | (BlockAssignment.end_date >= date),
    ).order_by(BlockAssignment.start_date.desc()))


def group_for_date(db: Session, emp: Employee, date: dt.date,
                   index: BlockIndex | None = None) -> str:
    """Группа (блок) сотрудника на конкретную дату — по истории переводов между блоками."""
    a = assignment_for_date(db, emp, date, index=index)
    return normalize_group(a.group if a else (emp.schedule_group or ""))
