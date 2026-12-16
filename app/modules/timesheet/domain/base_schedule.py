"""Индивидуальный шаблон и базовый график."""
import datetime as dt
import re
from dataclasses import dataclass

from .schedule.cycles import CycleError, working_flag
from .schedule.cycles import parse_custom_cycle as parse_custom_cycle
from .settings.defaults import DEFAULT_BASE, INVERTED_GROUP


@dataclass(frozen=True, slots=True)
class Assignment:
    group: str
    default_kind: str
    pattern: dict | None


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
        or group == INVERTED_GROUP,
        "cycle": own.get("cycle") or "",
        "anchor": own.get("anchor") or "",
        "off_weekdays": list(own.get("off_weekdays") or gcfg.get("off_weekdays") or []),
        "label": own.get("label") or "",
    }
    if kind == "week5" and not pat["off_weekdays"]:
        pat["off_weekdays"] = [5, 6]
    return pat


def clean_pattern(pattern: dict | None) -> dict:
    """Шаблон без пустых значений — в таком виде он хранится."""
    return {k: v for k, v in (pattern or {}).items() if v not in (None, "", [])}


class InvalidGroup(ValueError):
    def __init__(self, name: str, error: ValueError) -> None:
        super().__init__(name, error)
        self.name = name
        self.error = error


def validated_base(cycle: str, anchor: str, groups: dict, probe: dt.date) -> dict:
    try:
        dt.date.fromisoformat(anchor)
    except ValueError:
        raise ValueError("invalid_anchor") from None
    cfg: dict = {"cycle": cycle, "anchor": anchor, "groups": groups or DEFAULT_BASE["groups"]}
    for name, group in cfg["groups"].items():
        try:
            working_flag(cfg, group, probe)
        except ValueError as exc:
            raise InvalidGroup(name, exc) from exc
    return cfg


def validate_pattern(pattern: dict) -> dict:
    """Проверяет шаблон и нормализует выходные и числовой цикл."""
    kind = pattern.get("kind") or "base"
    if kind not in PATTERN_KINDS:
        raise CycleError("kind", kind)
    if kind == "week5":
        off = set(pattern.get("off_weekdays") or [])
        if not off:
            raise CycleError("missing_off")
        if len(off) > 3:
            raise CycleError("too_many_off")
        return dict(pattern, off_weekdays=sorted(off))
    if kind == "cycle":
        cycle = (pattern.get("cycle") or "").strip()
        if cycle.startswith("custom:"):
            parse_custom_cycle(cycle[7:])
            return dict(pattern, cycle=cycle)
        if not re.fullmatch(r"\d+\s*/\s*\d+", cycle):
            raise CycleError("format")
        w, o = (int(x) for x in re.split(r"\s*/\s*", cycle))
        if w <= 0 or o <= 0:
            raise CycleError("length")
        return dict(pattern, cycle=f"{w}/{o}")
    return dict(pattern, kind=kind)
