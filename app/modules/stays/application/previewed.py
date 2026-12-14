"""Операция шахматки «с предпросмотром»: тот же код показывает разницу и сохраняет (§4.6).

Предпросмотр выполняет операцию целиком и откатывает её; сохранение фиксирует. Новый
овербукинг без права ``stays.overbook`` не сохраняется: отказ 409 несёт предпросмотр
(``detail.diff``); сам предпросмотр отвечает обычным ответом с ``overbook_refused`` — текстом,
почему не сохранится (часть 2 §7).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.errors import Conflict

from ..ports.duty import DutyPort
from ..ports.reservations import PreviewStore
from . import preview


class OverbookRefusedError(Conflict):
    """Сохранение оставило бы бронь без объекта, а права «Овербукинг» нет → 409."""

    def __init__(self, text: str, diff: dict):
        super().__init__(text)
        self.diff = diff

    @property
    def detail(self) -> dict:
        return {"message": self.message, "overbook": True, "diff": self.diff}


class _Discard(Exception):
    """Служебный выход из транзакции: откатить всё, что записано внутри."""


def discarded[T](resources: preview.Preview[PreviewStore], action: Callable[[], T]) -> T:
    """Выполнить ``action`` и отменить все её записи. Результат ``action`` должен быть уже
    готовым словарём: после отката ORM-объекты просрочены."""
    box: list[T] = []
    try:
        with resources.store.transaction():
            box.append(action())
            raise _Discard
    except _Discard:
        pass
    return box[0]


def run_previewed(resources: preview.Preview[PreviewStore], operation: Callable[[], Any], *,
                  preview_only: bool, may_overbook: bool, window: preview.WindowInput | None = None,
                  duty: DutyPort | None = None) -> dict:
    """``{"preview", "result", "diff", "overbook_refused"}`` (последнее — ``None``, если отказа нет). ``operation`` пишет и журнал
    аудита и возвращает сериализованный результат."""
    refused: str | None = None

    def attempt() -> tuple[Any, dict]:
        nonlocal refused
        try:
            result, diff = preview.run_operation(resources, operation, window, duty if window else None,
                                                 may_overbook=may_overbook)
        except preview.OverbookRefused as e:
            if not preview_only:
                raise OverbookRefusedError(e.text, e.diff) from e
            refused = e.text
            return e.result, e.diff
        return result, diff

    if preview_only:
        result, diff = discarded(resources, attempt)
    else:
        with resources.store.transaction():
            result, diff = attempt()
    return {"preview": preview_only, "result": result, "diff": diff, "overbook_refused": refused}
