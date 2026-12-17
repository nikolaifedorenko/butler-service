"""Начало учёта и закрытие смены по местному времени объекта."""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

from app.core.errors import ConfirmationRequired, Conflict

SHIFT_END = dt.time(8)


def initial_start_date(local: dt.datetime, earliest: dt.date | None) -> dt.date:
    """Без истории учитываем вчерашнюю смену только до её окончания."""
    if earliest is not None:
        return earliest
    if local.time() < SHIFT_END:
        return local.date() - dt.timedelta(days=1)
    return local.date()


def close_deadline(day: dt.date, zone: dt.tzinfo | None) -> dt.datetime:
    return dt.datetime.combine(day + dt.timedelta(days=1), SHIFT_END, zone)


def due(day: dt.date, local_time: dt.datetime) -> bool:
    return local_time >= close_deadline(day, local_time.tzinfo)


def auto_closable(status: str, reopened_at: dt.datetime | None) -> bool:
    return status == "open" and reopened_at is None


@dataclass(frozen=True)
class Outcome:
    status: str
    result: str
    closed_at: dt.datetime | None
    close_reason: str
    reopened_at: dt.datetime | None


def close(status: str, areas: Iterable[str], cars_done: bool, now: dt.datetime, *,
          reason: str, force: bool, reopened_at: dt.datetime | None = None) -> Outcome:
    if status == "closed":
        raise Conflict("Отчёт уже закрыт")
    unfinished = sum(area != "done" for area in areas)
    partial = unfinished > 0 or not cars_done
    if partial and reason == "manual" and not force:
        parts = []
        if unfinished:
            parts.append(f"незакрытых областей: {unfinished}")
        if not cars_done:
            parts.append("шаг «Проверка электрокаров» не завершён")
        raise ConfirmationRequired("Смена будет неполной (" + ", ".join(parts) + "). Закрыть всё равно?",
                                   unanswered=unfinished)
    return Outcome("closed", "partial" if partial else "full", now, reason, reopened_at)


def reopen(status: str, now: dt.datetime) -> Outcome:
    if status != "closed":
        raise Conflict("Отчёт не закрыт — переоткрывать нечего")
    return Outcome("open", "", None, "", now)
