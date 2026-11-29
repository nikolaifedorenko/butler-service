"""seed_codes(cards, days, st) — собственные коды дней в аккумулятор (6.3, стадия 6).
Блок принимающего оплачиваемого дня получает placed_day = source_day (занимает ёмкость
раньше переносов); иначе placed_day = None (5.2)."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence

from ..day_card.receiver_ok import receiver_ok
from ..settings.types import Settings
from ..types.entities import Day
from ..types.results import DayCard
from .codes import Codes


def seed_codes(cards: Sequence[DayCard], days: Mapping[dt.date, Day], st: Settings) -> Codes:
    codes = Codes()
    for card in cards:
        placed = card.day if receiver_ok(days[card.day], st) else None
        for tariff, minutes in card.codes.items():
            codes.add(card.day, tariff, minutes, placed)
    return codes
