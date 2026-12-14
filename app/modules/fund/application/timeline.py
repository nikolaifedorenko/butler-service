"""Индекс снимков фонда для многократного поиска по дате на одном экране."""
from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from dataclasses import dataclass, field

from ..domain.snapshots import CategoryInfo, FundSnapshot, UnitInfo
from ..ports.read import VersionReader


@dataclass(frozen=True)
class FundTimeline:
    parts: list[tuple[dt.date, FundSnapshot]] = field(default_factory=list)   # по возрастанию даты
    _dates: list[dt.date] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # on() зовётся на каждый объект и день шахматки — даты границ считаются один раз
        object.__setattr__(self, "_dates", [d for d, _ in self.parts])

    def on(self, day: dt.date) -> FundSnapshot:
        """Снимок, действующий в сутки day (последняя версия с valid_from <= day)."""
        i = bisect_right(self._dates, day) - 1
        return self.parts[max(i, 0)][1]

    def boundaries(self) -> list[dt.date]:
        """Даты начала версий внутри диапазона (без первой)."""
        return self._dates[1:]

    def snapshots(self) -> list[FundSnapshot]:
        return [s for _, s in self.parts]

    def _near(self, day: dt.date) -> list[FundSnapshot]:
        """Снимок дня, затем более ранние, затем более поздние — для подписи сущности,
        которой в фонде дня нет (выведена или ещё не заведена)."""
        i = max(bisect_right(self._dates, day) - 1, 0)
        snaps = self.snapshots()
        return snaps[i::-1] + snaps[i + 1:]

    def unit(self, unit_id: int | None, day: dt.date) -> UnitInfo | None:
        """Объект на день; нет в фонде дня — ближайшее его состояние в диапазоне."""
        if self.parts and unit_id in (here := self.on(day)).units:
            return here.units[unit_id]
        return next((s.units[unit_id] for s in self._near(day) if unit_id in s.units), None)

    def category(self, category_id: int, day: dt.date) -> CategoryInfo | None:
        """Категория на день; нет в фонде дня — ближайшее её состояние в диапазоне."""
        if self.parts and category_id in (here := self.on(day)).categories:
            return here.categories[category_id]
        return next((s.categories[category_id] for s in self._near(day) if category_id in s.categories), None)


def timeline(reader: VersionReader, first: dt.date, last: dt.date) -> FundTimeline:
    return FundTimeline([(s.valid_from, s) for s in reader.published(first, last)])


def snapshot_on(reader: VersionReader, day: dt.date) -> FundSnapshot:
    """Фонд до начала первой версии отсутствует."""
    versions = timeline(reader, day, day)
    if not versions.parts:
        raise LookupError("дата раньше начала фонда")
    return versions.on(day)
