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

from ..domain import base_schedule as schedule
from ..domain.base_schedule import (
    DEFAULT_BASE,
    PATTERN_KINDS,
    InvalidGroup,
    clean_pattern,
    effective_pattern,
    parse_pattern,
)
from ..domain.schedule.cycles import CycleError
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


def _cycle_message(error: ValueError) -> str:
    if not isinstance(error, CycleError):
        return str(error)
    return {
        "kind": "Неизвестный тип шаблона: {}",
        "missing_off": "Для пятидневки выберите хотя бы один выходной день недели",
        "too_many_off": "Слишком много выходных: для пятидневки их два (максимум три)",
        "format": "Цикл задаётся как 3/3, 1/3, 4/2 или custom:РРВВРВ",
        "length": "В цикле должны быть и рабочие, и выходные дни",
        "blank": "Пустой цикл: задайте последовательность вроде «РРВВВВРР»",
        "symbol": "Непонятный символ цикла: «{}» (ожидается Р или В)",
        "empty": "Пустой цикл",
        "no_work": "В цикле нет рабочих дней",
        "invalid": "Некорректный цикл: {}",
    }[error.code].format(error.value)


def parse_custom_cycle(cycle: str) -> list[bool]:
    try:
        return schedule.parse_custom_cycle(cycle)
    except CycleError as exc:
        raise ValueError(_cycle_message(exc)) from exc


def working_flag(cfg: dict, pat: dict, date: dt.date) -> bool:
    try:
        return schedule.working_flag(cfg, pat, date)
    except CycleError as exc:
        raise ValueError(_cycle_message(exc)) from exc


def validated_base(cycle: str, anchor: str, groups: dict, probe: dt.date) -> dict:
    try:
        return schedule.validated_base(cycle, anchor, groups, probe)
    except InvalidGroup as exc:
        raise ValueError(f"Блок «{exc.name}»: {_cycle_message(exc.error)}") from exc
    except ValueError:
        raise ValueError("Опорная дата должна быть в формате ГГГГ-ММ-ДД") from None


def validate_pattern_label(pattern: dict) -> str:
    """Проверка индивидуального шаблона; возвращает человекочитаемое описание."""
    kind = pattern.get("kind") or "base"
    value = (pattern.get("value") or "").strip()
    tail = f", значение {value}" if value else ""
    try:
        checked = schedule.validate_pattern(pattern)
    except CycleError as exc:
        raise ValueError(_cycle_message(exc)) from exc
    if kind == "week5":
        days = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
        return "Пятидневка, выходные: " + ", ".join(days[d] for d in checked["off_weekdays"]) + tail
    if kind == "cycle":
        cycle = checked["cycle"]
        if cycle.startswith("custom:"):
            return f"Цикл «{cycle[7:]}»" + tail
        return f"Цикл {cycle}" + tail
    if kind == "manual":
        return "Ячейки заполняются вручную (автоматически график не строится)"
    return "Базовый цикл объекта" + tail
