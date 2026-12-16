"""
Базовый цикл объекта и индивидуальные шаблоны блоков.

Что откуда берётся:
  * «Смена 1» / «Смена 2» — БАЗОВЫЙ ЦИКЛ ОБЪЕКТА из настроек объекта (цикл + опорная дата
    + смена блока + противофаза). Одинаков для всех сотрудников блока, действует на все месяцы.
  * «Пятидневка» — выходные дни у каждого свои (вс/пн, пт/сб, сб/вс…), поэтому шаблон
    хранится в истории блоков сотрудника (BlockAssignment.pattern), а не в настройках.
  * «Другие смены» — индивидуальный цикл (3/3, 1/3, сутки через трое, «РРВВРВ») или ручное заполнение.

Ручные ячейки графика — ИСКЛЮЧЕНИЯ (отпуск, больничный, подмена) и перекрывают шаблон.
Значение рабочего дня («Я 10,75»…) задаёт шаблон сотрудника; история правок самого
словаря смен — в app/shiftrev.py (на расчёт графика она не влияет).
"""
from __future__ import annotations

import datetime as dt

from ..domain.base_schedule import (
    DEFAULT_BASE,
    PATTERN_KINDS,
    clean_pattern,
    effective_pattern,
    parse_pattern,
    validate_pattern_label,
    validated_base,
    working_flag,
)
from ..ports.grid import PatternWorker, ScheduleConfig

__all__ = ["DEFAULT_BASE", "PATTERN_KINDS", "clean_pattern", "load_base_config", "parse_pattern",
           "pattern_for_date", "save_base_config", "validate_pattern_label", "validated_base", "working_flag"]


def load_base_config(store: ScheduleConfig) -> dict:
    return store.base()


def save_base_config(store: ScheduleConfig, cfg: dict) -> None:
    store.save(cfg.get("cycle", "2/2"), cfg.get("anchor", "2024-01-01"), cfg.get("groups") or {})


def pattern_for_date(store: ScheduleConfig, emp: PatternWorker, date: dt.date,
                     cfg: dict | None = None) -> dict:
    """Эффективный шаблон сотрудника в дату: индивидуальный важнее общих настроек блока."""
    return effective_pattern(cfg or store.base(), store.assignment(emp, date))
