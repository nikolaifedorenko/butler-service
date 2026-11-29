"""CHK-MODIFIER-CONFLICT: нет двух записей одного уровня одного модификатора, матчащих
один день, независимо от равенства значений (3.5, 5.3)."""
from __future__ import annotations

from ...types.entities import Period
from ..types import ModifierEntry, Settings
from ._violations import Violation
from .modifier_scope import scope_level

CHK_MODIFIER_CONFLICT = "CHK-MODIFIER-CONFLICT"


def check_modifier_conflict(st: Settings) -> list[Violation]:
    entries: list[tuple[int, ModifierEntry, Period, int]] = []
    for i, entry in enumerate(st.modifiers):
        dates = entry.period if entry.day is None else Period(entry.day, entry.day)
        level = scope_level(entry)
        if dates is not None and level is not None:
            entries.append((i, entry, dates, level))
    out: list[Violation] = []
    for ai, (i, a, a_dates, la) in enumerate(entries):
        for j, b, b_dates, lb in entries[ai + 1:]:
            if (a.name, a.employee_id, a.group, la) != (b.name, b.employee_id, b.group, lb):
                continue
            first_shared_day = max(a_dates.start, b_dates.start)
            if first_shared_day <= min(a_dates.end, b_dates.end):
                out.append((CHK_MODIFIER_CONFLICT, {
                    "name": a.name, "level": la, "entries": (i, j),
                    "scopes": (_brief(a), _brief(b)),
                    "day": first_shared_day,
                }))
    return out


def _brief(entry: ModifierEntry) -> dict[str, object]:
    return {"employee_id": entry.employee_id, "group": entry.group,
            "day": entry.day,
            "period_start": None if entry.period is None else entry.period.start,
            "period_end": None if entry.period is None else entry.period.end}
