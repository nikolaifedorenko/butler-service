"""Разбор и расчёт циклов базового графика."""
import datetime as dt
import re

from ..settings.defaults import OFF_CHARS, WORK_CHARS


class CycleError(ValueError):
    def __init__(self, code: str, value: str = "") -> None:
        super().__init__(code, value)
        self.code = code
        self.value = value


def parse_custom_cycle(cycle: str) -> list[bool]:
    raw = (cycle or "").strip().lower()
    if not raw:
        raise CycleError("blank")
    tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
    symbols = tokens if all(len(t) == 1 for t in tokens) else raw.replace(" ", "")
    out: list[bool] = []
    for symbol in symbols:
        if symbol in WORK_CHARS:
            out.append(True)
        elif symbol in OFF_CHARS:
            out.append(False)
        else:
            raise CycleError("symbol", symbol)
    if not out:
        raise CycleError("empty")
    if not any(out):
        raise CycleError("no_work")
    return out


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
        raise CycleError("invalid", cycle)
    work_n, off_n = int(m.group(1)), int(m.group(2))
    if work_n <= 0 or work_n + off_n <= 0:
        raise CycleError("invalid", cycle)
    flag = (idx % (work_n + off_n)) < work_n
    return (not flag) if pat.get("invert") else flag
