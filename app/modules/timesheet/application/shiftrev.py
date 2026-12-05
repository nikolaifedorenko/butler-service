"""История правок словаря смен: что и когда менялось.

Зачем: словарь смен редактируют (добавили 10:00–22:00, поработали месяц, поменяли часы).
Сама правка применяется к смене сразу, а прежние значения остаются в истории:
  * удаление смены = архивация (active=False, archived_at), строка остаётся в БД;
  * изменение значений фиксирует прежние как ревизию ShiftRevision с даты EPOCH,
    новые — ревизией с даты правки; историю показывает словарь (счётчик «N изм.»
    и GET /shift-types/{id}/revisions).

Расчёт графика исторические значения не читает: с 18.10.2026 значение рабочего дня
задаёт шаблон сотрудника (ключи CFG-WINDOWS), а не словарная смена на дату.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import local_date

from ..adapters.orm import ShiftRevision, ShiftType

REV_FIELDS = ("code", "name", "kind", "start_time",
              "end_time", "overnight", "color", "is_working", "counts_as_worked",
              "is_default_off", "doc_type")

EPOCH = dt.date(2000, 1, 1)      # «значения действовали с начала времён»


def freeze_before_update(db: Session, shift: ShiftType, effective_from: dt.date) -> None:
    """Зафиксировать текущие значения смены как действующие в прошлом,
    чтобы предстоящее изменение не переписало историю."""
    existing = db.scalar(select(ShiftRevision).where(
        ShiftRevision.shift_type_id == shift.id).limit(1))
    if existing is None:
        db.add(ShiftRevision(shift_type_id=shift.id, valid_from=EPOCH,
                             **{f: getattr(shift, f) for f in REV_FIELDS}))
    db.flush()


def add_revision(db: Session, shift: ShiftType, effective_from: dt.date) -> ShiftRevision:
    """Записать новые значения смены, действующие с `effective_from`."""
    rev = ShiftRevision(shift_type_id=shift.id, valid_from=effective_from,
                        **{f: getattr(shift, f) for f in REV_FIELDS})
    db.add(rev)
    db.flush()
    return rev


def archive_shift(db: Session, shift: ShiftType) -> None:
    """«Удаление» смены из словаря = архивация: строка и история остаются."""
    freeze_before_update(db, shift, local_date())
    shift.active = False
    shift.archived_at = local_date()
    db.flush()
