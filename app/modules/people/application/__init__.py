"""Application-слой people — публичная граница модуля (R3/R4).

Ре-экспорт: модели справочника (catalog), группы графика и имена (domain), функции
трудоустройства (employment).
"""
from ..domain.groups import (  # noqa: F401
    GROUP_FIVEDAY,
    GROUP_META,
    GROUP_ORDER,
    GROUP_OTHER,
    GROUP_SHIFT1,
    GROUP_SHIFT2,
    LEGACY_NAMES,
    group_choices,
    group_index,
    normalize_group,
    sorted_groups,
)
from ..domain.names import TRANSLIT, slugify_username, suggest_genitive  # noqa: F401
from .catalog import (  # noqa: F401
    Department,
    EmergencyContact,
    Employee,
    EmploymentPeriod,
    PositionHistory,
    Subdivision,
)
from .employment import (  # noqa: F401
    close_period,
    employed_on,
    ensure_periods,
    legacy_period,
    open_period,
    periods_of,
    ranges_from_periods,
)
