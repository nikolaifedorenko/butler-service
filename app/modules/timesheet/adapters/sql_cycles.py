"""Пакетный доступ к исходным данным для заполнения Табеля по циклам."""
from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings_store import Setting
from app.modules.people.application import GROUP_META, normalize_group
from app.modules.people.models import Employee

from ..domain.settings.types import Settings
from ..domain.types.entities import Period
from ..ports.grid import DEFAULT_BASE, PatternWorker
from ..ports.tabel import Assignment, Worker
from .block_assignments import BlockIndex, assignment_for_date
from .orm import BaseScheduleConfig, BlockAssignment, TabelDay
from .sql_settings import SqlSettingsAdapter


def load_base_config(db: Session) -> dict:
    """Базовый цикл объекта; пока он не сохранён, действуют значения по умолчанию."""
    cfg = copy.deepcopy(DEFAULT_BASE)
    row = db.get(BaseScheduleConfig, 1)
    if row is None:
        return cfg
    if row.cycle:
        cfg["cycle"] = row.cycle
    if row.anchor:
        cfg["anchor"] = row.anchor
    # старые названия блоков («Администрация») приводим к текущим
    cfg["groups"] = {normalize_group(k): v for k, v in (row.groups or {}).items()}
    return cfg


def lock_employee_inputs(db: Session, employee_ids: Iterable[int]) -> None:
    """Массовые правки блокируют сотрудников в одном порядке, до чтения входа."""
    ids = set(employee_ids)
    if ids:
        db.execute(select(Employee.id).where(Employee.id.in_(ids))
                   .order_by(Employee.id).with_for_update()).all()


class SqlCycleBatch:
    def __init__(self, db: Session, ids: list[int], first: dt.date, last: dt.date):
        self.db = db
        self.index = BlockIndex.load(db, ids)
        self.rows = {(r.employee_id, r.date): r for r in db.scalars(select(TabelDay).where(
            TabelDay.employee_id.in_(ids), TabelDay.date >= first, TabelDay.date <= last))} if ids else {}

    def assignment(self, employee: Worker, day: dt.date) -> Assignment:
        a = self.index.for_date(employee.id, day)
        return _assignment(a, employee.schedule_group)

    def manual(self, employee_id: int, day: dt.date) -> bool:
        row = self.rows.get((employee_id, day))
        return row is not None and row.source == "manual"

    def write(self, employee_id: int, day: dt.date, code: str, minutes: int,
              actor_id: int | None, at: dt.datetime) -> None:
        row = self.rows.get((employee_id, day))
        if row is None:
            row = TabelDay(employee_id=employee_id, date=day)
            self.db.add(row)
            self.rows[(employee_id, day)] = row
        row.code, row.plan_minutes, row.source = code, minutes, "cycle"
        row.updated_by, row.updated_at = actor_id, at


def _assignment(row: BlockAssignment | None, default_group: str) -> Assignment:
    group = normalize_group(row.group) if row else normalize_group(default_group or "")
    return Assignment(group, GROUP_META.get(group, {}).get("kind") or "base",
                      row.pattern if row is not None else None)


class SqlScheduleConfig:
    def __init__(self, db: Session, index: BlockIndex | None = None) -> None:
        self.db = db
        self.index = index

    def base(self) -> dict:
        return load_base_config(self.db)

    def save(self, cycle: str, anchor: str, groups: dict) -> None:
        row = self.db.get(BaseScheduleConfig, 1)
        if row is None:
            row = BaseScheduleConfig(id=1)
            self.db.add(row)
        row.cycle = cycle
        row.anchor = anchor
        row.groups = {normalize_group(k): v for k, v in groups.items()}

    def assignment(self, employee: PatternWorker, day: dt.date) -> Assignment:
        row = assignment_for_date(self.db, employee, day, index=self.index)
        return _assignment(row, employee.schedule_group)

    def settings(self, period: Period) -> Settings:
        return SqlSettingsAdapter(self.db).load(period)

    def rules(self) -> dict[str, str]:
        return {s.key: s.value for s in self.db.scalars(select(Setting))}
