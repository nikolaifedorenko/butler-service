"""Параметры объекта и изменения отдельных правил."""

import datetime as dt
from collections.abc import Sequence
from typing import Protocol


class Version(Protocol):
    id: int
    valid_from: dt.date
    note: str
    payload: dict


class RuleStore(Protocol):
    def current(self, on: dt.date) -> Version | None: ...
    def upcoming(self, today: dt.date) -> Sequence[Version]: ...
    def counts(self) -> dict[str, int]: ...
    def put(self, key: str, value: str, description: str) -> None: ...
    def flush(self) -> None: ...
