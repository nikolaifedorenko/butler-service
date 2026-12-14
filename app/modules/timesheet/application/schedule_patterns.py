"""Разбор произвольного цикла графика: «РРВВВВРР», «11000011», «Р Р В В» (Р/В, 1/0, W/O).

Им пользуется базовый цикл сотрудника (base_schedule). Генераторы «N/M» и пресеты жили здесь
для массового заполнения Графика (POST /api/schedule/fill-pattern) — операция удалена.
"""
from __future__ import annotations

import datetime as dt
import re

from ..ports.tabel import Assignment

WORK_CHARS = {"р", "r", "w", "1", "я", "+", "work"}
OFF_CHARS = {"в", "v", "o", "0", "вых", "-", "off"}


def parse_custom_cycle(cycle: str) -> list[bool]:
    """«РРВВВВРР» / «11000011» / «Р Р В В» → список [рабочий?]."""
    raw = (cycle or "").strip().lower()
    if not raw:
        raise ValueError("Пустой цикл: задайте последовательность вроде «РРВВВВРР»")
    tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
    out: list[bool] = []
    if all(len(t) == 1 for t in tokens):
        for tok in tokens:
            if tok in WORK_CHARS:
                out.append(True)
            elif tok in OFF_CHARS:
                out.append(False)
            else:
                raise ValueError(f"Непонятный символ цикла: «{tok}» (ожидается Р или В)")
    else:
        # строка слитно: разбираем посимвольно
        for ch in raw.replace(" ", ""):
            if ch in WORK_CHARS:
                out.append(True)
            elif ch in OFF_CHARS:
                out.append(False)
            else:
                raise ValueError(f"Непонятный символ цикла: «{ch}» (ожидается Р или В)")
    if not out:
        raise ValueError("Пустой цикл")
    if not any(out):
        raise ValueError("В цикле нет рабочих дней")
    return out



PATTERN_KINDS = ("base", "week5", "cycle", "manual")


def parse_pattern(pattern: dict | None) -> dict:
    """Индивидуальный шаблон из BlockAssignment.pattern — копия; пусто или неизвестный вид — нет шаблона."""
    if not pattern or (pattern.get("kind") or "") not in PATTERN_KINDS:
        return {}
    return dict(pattern)


def effective_pattern(cfg: dict, assignment: Assignment) -> dict:
    """В дату назначения индивидуальный шаблон имеет приоритет над настройками блока."""
    own = parse_pattern(assignment.pattern)
    group = assignment.group
    gcfg = (cfg.get("groups") or {}).get(group) or {}
    kind = own.get("kind") or assignment.default_kind

    pat = {
        "kind": kind,
        "group": group,
        # значение рабочего дня (ключ CFG-WINDOWS, «Я 10,75»): своё из истории
        # переводов, иначе значение блока из общих настроек
        "value": own.get("value") or gcfg.get("value") or "",
        "shift_code": own.get("shift_code") or gcfg.get("shift_code") or "",
        # Смена 2 — всегда противофаза: системное правило, не настройка
        "invert": bool(own.get("invert", gcfg.get("invert", False)))
        or group == "Смена 2",
        "cycle": own.get("cycle") or "",
        "anchor": own.get("anchor") or "",
        "off_weekdays": list(own.get("off_weekdays") or gcfg.get("off_weekdays") or []),
        "label": own.get("label") or "",
    }
    if kind == "week5" and not pat["off_weekdays"]:
        pat["off_weekdays"] = [5, 6]
    return pat


def working_flag(cfg: dict, pat: dict, date: dt.date) -> bool:
    """Рабочий ли день по шаблону. Устойчиво к любой опорной дате (прошлой и будущей):
    фаза считается через математический остаток, отрицательные индексы корректны."""
    kind = pat.get("kind") or "base"

    if kind == "week5":
        off_weekdays = set(pat.get("off_weekdays") or [5, 6])
        return date.weekday() not in off_weekdays

    cycle = (pat.get("cycle") or "").strip() or (cfg.get("cycle") or "2/2")
    anchor_raw = pat.get("anchor") or cfg.get("anchor") or "2024-01-01"
    try:
        anchor = dt.date.fromisoformat(str(anchor_raw))
    except ValueError:
        anchor = dt.date(2024, 1, 1)
    idx = (date - anchor).days

    if cycle.startswith("custom:"):
        seq = parse_custom_cycle(cycle[7:])
        return seq[idx % len(seq)]
    m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", cycle)
    if not m:
        raise ValueError(f"Некорректный цикл: {cycle}")
    work_n, off_n = int(m.group(1)), int(m.group(2))
    if work_n <= 0 or work_n + off_n <= 0:
        raise ValueError(f"Некорректный цикл: {cycle}")
    flag = (idx % (work_n + off_n)) < work_n
    return (not flag) if pat.get("invert") else flag
