"""Правила оформления ячеек Графика и Факта без чтения из хранилища."""
from __future__ import annotations

import datetime as dt
from typing import Protocol

from ..domain.settings.types import Settings
from ..ports.screens import Colors
from .errors import TimesheetRowCorruptError


class _Plan(Protocol):
    @property
    def employee_id(self) -> int: ...
    @property
    def code(self) -> str: ...
    @property
    def plan_minutes(self) -> int: ...


def covers_window(st: Settings, row: _Plan | None, day: dt.date,
                  start_local: dt.datetime, end_local: dt.datetime) -> bool:
    """Отсутствие покрывает рабочее окно значения Табеля дня целиком (EX-29).

    ЕДИНСТВЕННОЕ правило «выходного за часы»: его используют заявления
    (absence-period), сетка Графика (плашка и whole_shift) и Гант Факта
    (цвет дня); второй копии правила нет (дух антипаттерна 12.23)."""
    from ..domain.day_card.fmt_hours import fmt_hours

    if (end_local - start_local) >= dt.timedelta(hours=23):
        return True
    if row is None:
        return False
    policy = st.day_code_policy.get(row.code)
    if policy is None or not policy.carries_hours or not row.plan_minutes:
        return False
    try:
        hours = fmt_hours(row.plan_minutes)
    except ValueError as exc:
        # Битая строка Табеля (план не кратен 15, CHK-PLAN-FORMAT): типизированный
        # отказ (409) вместо сырого ValueError → 500.
        raise TimesheetRowCorruptError(row.employee_id, day, row.plan_minutes) from exc
    window = st.windows.get(f"{row.code} {hours}")
    if window is None:
        return False
    midnight = dt.datetime.combine(day, dt.time(0), st.tz)
    win_start = midnight + dt.timedelta(minutes=window.start_minute)
    win_end = midnight + dt.timedelta(minutes=window.end_minute)
    return start_local <= win_start and end_local >= win_end


def pick_cell_color(lookups: Colors, shift_hm: tuple[str, str] | None,
                    tabel_code: str | None, whole_off_color: str | None = None) -> str | None:
    """Цвет ячейки/полосы: плашка отсутствия → цвет вида; смена → цвет словарной
    смены с тем же окном; иначе — цвет кода Табеля из presentation настроек."""
    work_types, code_colors = lookups
    if whole_off_color:
        return whole_off_color
    if shift_hm:
        wt = work_types.get(shift_hm)
        if wt is not None and (wt.color or "").strip():
            return wt.color
    if tabel_code:
        return code_colors.get(tabel_code)
    return None


def no_employee(**known: int | None) -> dict[str, int | None]:
    """Ключи ``emp_brief`` без значений — для записи, у которой сотрудника в базе нет."""
    return {**dict.fromkeys(("id", "full_name", "short_name", "position", "group", "color", "tab_number")),
            **known}
