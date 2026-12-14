"""Пакетный доступ к исходным данным для заполнения Табеля по циклам."""
from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.application import GROUP_META, Employee, normalize_group

from ..ports.tabel import Assignment, Worker
from .block_assignments import BlockIndex
from .orm import BaseScheduleConfig, TabelDay

DEFAULT_BASE = {
    "cycle": "2/2",
    "anchor": "2024-01-01",          # любой день в прошлом, когда Смена 1 была РАБОЧЕЙ
    # Смена 2 работает в противофазе со Сменой 1 — системное правило,
    # не настройка. Значение рабочего дня («Я 10,75»…) живёт в шаблоне сотрудника.
    "groups": {
        "Смена 1": {},
        "Смена 2": {},
        "Пятидневка": {"off_weekdays": [5, 6]},
    },
}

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
        group = normalize_group(a.group) if a else normalize_group(employee.schedule_group)
        return Assignment(group, GROUP_META.get(group, {}).get("kind") or "base",
                          a.pattern if a is not None else None)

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
