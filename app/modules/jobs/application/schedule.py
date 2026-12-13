"""Расписание: периодические задачи модулей и их постановка в очередь.

Расписание — строки ``jobs_schedule``, которые ``sync`` приводит к списку из манифестов. ``tick`` кладёт
в очередь задачи тех, у кого срок наступил; у одного расписания не бывает двух незавершённых задач
(частичный уникальный индекс), поэтому медленная задача не копит очередь. Несколько воркеров
тикают без гонок: строки расписания берутся ``FOR UPDATE SKIP LOCKED``.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from app.core.manifest import JobSpec
from app.core.time import now as _now

from ..ports.schedule import ScheduleStore


def sync(store: ScheduleStore, specs: Sequence[JobSpec], *, now: dt.datetime | None = None) -> None:
    """Привести расписание к списку задач с периодом: новые — запускаются сразу, изменённый период
    обновляется, исчезнувшие — отключаются (история остаётся)."""
    moment = now or _now()
    wanted = {s.name: s.every_seconds for s in specs if s.every_seconds}
    with store.transaction():
        have = store.load_names()
        for name, every in wanted.items():
            if name not in have:
                store.create(name, every, moment)
            else:
                store.enable(name, every)
        for name in have:
            if name not in wanted:
                store.disable(name)


def tick(store: ScheduleStore, specs: Sequence[JobSpec], *, now: dt.datetime | None = None) -> int:
    """Положить в очередь задачи расписаний, чей срок наступил. Возвращает, сколько поставлено."""
    moment = now or _now()
    by_name = {s.name: s for s in specs}
    with store.transaction():
        due = store.lock_due(moment)
        put = 0
        for row in due:
            spec = by_name.get(row.name)
            if spec is not None:
                put += store.enqueue_once(row.name, moment, spec.max_attempts)
            store.advance(row.name, moment, moment + dt.timedelta(seconds=row.every_seconds))
    return put
