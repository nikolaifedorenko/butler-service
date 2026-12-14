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
import re

from ..ports.grid import DEFAULT_BASE, PatternWorker, ScheduleConfig
from .schedule_patterns import PATTERN_KINDS, effective_pattern, parse_custom_cycle, parse_pattern, working_flag

__all__ = ["DEFAULT_BASE", "PATTERN_KINDS", "clean_pattern", "load_base_config", "parse_pattern",
           "pattern_for_date", "save_base_config", "validate_pattern_label", "working_flag"]


def load_base_config(store: ScheduleConfig) -> dict:
    return store.base()


def save_base_config(store: ScheduleConfig, cfg: dict) -> None:
    store.save(cfg.get("cycle", "2/2"), cfg.get("anchor", "2024-01-01"), cfg.get("groups") or {})


def clean_pattern(pattern: dict | None) -> dict:
    """Шаблон без пустых значений — в таком виде он хранится."""
    return {k: v for k, v in (pattern or {}).items() if v not in (None, "", [])}


def validate_pattern_label(pattern: dict) -> str:
    """Проверка индивидуального шаблона; возвращает человекочитаемое описание."""
    kind = pattern.get("kind") or "base"
    value = (pattern.get("value") or "").strip()
    tail = f", значение {value}" if value else ""
    if kind not in PATTERN_KINDS:
        raise ValueError(f"Неизвестный тип шаблона: {kind}")
    if kind == "week5":
        off = set(pattern.get("off_weekdays") or [])
        if not off:
            raise ValueError("Для пятидневки выберите хотя бы один выходной день недели")
        if len(off) > 3:
            raise ValueError("Слишком много выходных: для пятидневки их два (максимум три)")
        return "Пятидневка, выходные: " + ", ".join(
            ["пн", "вт", "ср", "чт", "пт", "сб", "вс"][d] for d in sorted(off)) + tail
    if kind == "cycle":
        cycle = (pattern.get("cycle") or "").strip()
        if cycle.startswith("custom:"):
            parse_custom_cycle(cycle[7:])
            return f"Цикл «{cycle[7:]}»" + tail
        if not re.fullmatch(r"\d+\s*/\s*\d+", cycle):
            raise ValueError("Цикл задаётся как 3/3, 1/3, 4/2 или custom:РРВВРВ")
        w, o = (int(x) for x in re.split(r"\s*/\s*", cycle))
        if w <= 0 or o <= 0:
            raise ValueError("В цикле должны быть и рабочие, и выходные дни")
        return f"Цикл {w}/{o}" + tail
    if kind == "manual":
        return "Ячейки заполняются вручную (автоматически график не строится)"
    return "Базовый цикл объекта" + tail


def pattern_for_date(store: ScheduleConfig, emp: PatternWorker, date: dt.date,
                     cfg: dict | None = None) -> dict:
    """Эффективный шаблон сотрудника в дату: индивидуальный важнее общих настроек блока."""
    return effective_pattern(cfg or store.base(), store.assignment(emp, date))
