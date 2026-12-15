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

from app.core.time import local_date

from ..ports.shift_dictionary import RevisionRow, RevisionStore, ShiftRow

REV_FIELDS = ("code", "name", "kind", "start_time",
              "end_time", "overnight", "color", "is_working", "counts_as_worked",
              "is_default_off", "doc_type")

EPOCH = dt.date(2000, 1, 1)      # «значения действовали с начала времён»


def freeze_before_update(store: RevisionStore, shift: ShiftRow, effective_from: dt.date) -> None:
    """Зафиксировать текущие значения смены как действующие в прошлом,
    чтобы предстоящее изменение не переписало историю."""
    if not store.has_revisions(shift.id):
        store.add_revision(shift.id, EPOCH, {f: getattr(shift, f) for f in REV_FIELDS})
    store.flush()


def add_revision(store: RevisionStore, shift: ShiftRow, effective_from: dt.date) -> RevisionRow:
    """Записать новые значения смены, действующие с `effective_from`."""
    rev = store.add_revision(shift.id, effective_from, {f: getattr(shift, f) for f in REV_FIELDS})
    store.flush()
    return rev


def archive_shift(store: RevisionStore, shift: ShiftRow) -> None:
    """«Удаление» смены из словаря = архивация: строка и история остаются."""
    freeze_before_update(store, shift, local_date())
    shift.active = False
    shift.archived_at = local_date()
    store.flush()
