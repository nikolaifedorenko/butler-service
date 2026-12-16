"""Кадровая история. Даты окончания включаются в период."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.core.errors import Conflict, Validation


@dataclass(frozen=True, slots=True)
class BlockSpan:
    start: dt.date
    end: dt.date | None
    group: str


def normalized_ends(blocks: Sequence[BlockSpan]) -> dict[int, dt.date | None]:
    """По упорядоченной истории вернуть индексы сохраняемых блоков и новые окончания."""
    ends: dict[int, dt.date | None] = {}
    for i, block in enumerate(blocks):
        if ends:
            prev = next(reversed(ends))
            end = ends[prev]
            if end is None or end >= block.start:
                if block.start <= blocks[prev].start:
                    ends.pop(prev)
                else:
                    ends[prev] = block.start - dt.timedelta(days=1)
        if ends:
            prev = next(reversed(ends))
            if blocks[prev].group == block.group and ends[prev] == block.start - dt.timedelta(days=1):
                ends[prev] = block.end
                continue
        ends[i] = block.end
    return ends


def resumes(start: dt.date, end: dt.date | None, since: dt.date) -> bool:
    return end is not None and start <= since and (since - end).days <= 1


def directory_name(raw: str, *, department: bool) -> str:
    name = raw.strip()
    if not name:
        raise Validation("Название департамента не может быть пустым" if department
                         else "Название службы не может быть пустым")
    return name


def ensure_available(name: str, taken: bool, *, department: bool) -> None:
    if taken:
        kind = "Департамент" if department else "Служба"
        raise Conflict(f"{kind} «{name}» уже есть")


@dataclass
class BlockChange:
    """Данные перевода блока графика (роутер собирает из DTO)."""

    group: str
    kind: str = ""
    value: str = ""               # значение рабочего дня («Я 10,75») — ключ CFG-WINDOWS
    shift_code: str = ""          # легаси-поле старых паттернов, не используется
    cycle: str = ""
    anchor: str | None = None
    off_weekdays: list[int] = field(default_factory=list)
    label: str = ""


def parse_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise Validation("Дата должна быть в формате ГГГГ-ММ-ДД") from exc


def individual_pattern(data: BlockChange, default_kind: str) -> dict:
    kind = (data.kind or default_kind or "base").strip()
    if kind == "base":
        return {}
    pattern: dict = {"kind": kind}
    if data.value.strip():
        pattern["value"] = data.value.strip()
    if kind == "week5":
        pattern["off_weekdays"] = sorted({int(d) % 7 for d in data.off_weekdays})
    if kind == "cycle":
        pattern["cycle"] = (data.cycle or "").strip() or "3/3"
        if data.anchor:
            pattern["anchor"] = data.anchor
    if data.label.strip():
        pattern["label"] = data.label.strip()
    return pattern
