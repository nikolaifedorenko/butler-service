"""Наблюдение за очередью: просрочка расписаний, счётчики статусов, проверка воркера и метрики."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete

from app.bootstrap import jobs_worker
from app.bootstrap.metrics import StateCollector
from app.modules.jobs.adapters.monitoring import SqlQueueMonitor
from app.modules.jobs.adapters.orm import DONE, FAILED, QUEUED, RUNNING, Job, Schedule
from app.modules.jobs.application import stats

T0 = dt.datetime(2030, 1, 1, 12, 0, tzinfo=dt.UTC)


def at(seconds: float = 0) -> dt.datetime:
    return T0 + dt.timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def _clean(db):
    def wipe():
        db.rollback()
        db.execute(delete(Job))
        db.execute(delete(Schedule))
        db.commit()
    wipe()
    yield
    wipe()


def _schedule(db, name, every, next_run, enabled=True):
    db.add(Schedule(name=name, every_seconds=every, next_run_at=next_run, enabled=enabled))
    db.commit()


def test_lag_is_zero_until_due_and_grows_after(db):
    _schedule(db, "night_sync", 60, at(30))
    _schedule(db, "media_cleanup", 86400, at(-500))
    _schedule(db, "off", 60, at(-9999), enabled=False)
    lags = stats.schedule_lags(SqlQueueMonitor(db), now=T0)
    assert lags == {"night_sync": 0.0, "media_cleanup": 500.0}, "отключённые расписания не считаются"


def test_overdue_needs_more_than_three_periods(db, sql_counter):
    _schedule(db, "fast", 60, at(-170))        # предел max(120, 180) = 180 с: ещё в срок
    _schedule(db, "stuck", 60, at(-200))       # просрочено больше предела
    _schedule(db, "daily", 86400, at(-86400))  # сутки просрочки при пределе трое суток — не авария
    with sql_counter() as queries:
        assert stats.overdue(SqlQueueMonitor(db), now=T0) == ["stuck"]
    assert queries["total"] == 1


def test_overdue_checks_one_snapshot_when_schedule_is_enabled_concurrently(db, app_stack, monkeypatch):
    _schedule(db, "original", 60, at(-200))
    execute = db.execute

    def execute_and_add_schedule(*args, **kwargs):
        result = execute(*args, **kwargs)
        monkeypatch.setattr(db, "execute", execute)
        with app_stack["SessionLocal"]() as other:
            _schedule(other, "new", 60, at(-200))
        return result

    monkeypatch.setattr(db, "execute", execute_and_add_schedule)
    assert stats.overdue(SqlQueueMonitor(db), now=T0) == ["original"]
    assert stats.overdue(SqlQueueMonitor(db), now=T0) == ["new", "original"]


def test_recent_failures(db):
    db.add_all([Job(name="a", status=QUEUED, run_at=T0),
                Job(name="b", status=FAILED, run_at=T0, finished_at=at(-3600)),
                Job(name="c", status=FAILED, run_at=T0, finished_at=at(-3 * 86400))])
    db.commit()
    assert stats.failed_since(SqlQueueMonitor(db), 24, now=T0) == 1


def test_active_queue_counts_and_oldest_ready_wait_use_one_query(db, sql_counter):
    db.add_all([
        Job(name="oldest", status=QUEUED, run_at=at(-35.5), created_at=at(-120)),
        Job(name="due_now", status=QUEUED, run_at=T0),
        Job(name="retry_later", status=QUEUED, run_at=at(80), created_at=at(-200)),
        Job(name="running", status=RUNNING, run_at=at(-210)),
        Job(name="completed", status=DONE, run_at=at(-300)),
        Job(name="failed", status=FAILED, run_at=at(-300)),
    ])
    db.commit()
    with sql_counter() as queries:
        health = stats.active_queue(SqlQueueMonitor(db), now=T0)
    assert (health.queued, health.running, health.oldest_ready_wait_seconds) == (3, 1, 35.5)
    assert queries["total"] == 1


def test_active_queue_wait_is_zero_until_a_task_is_ready(db):
    empty = stats.active_queue(SqlQueueMonitor(db), now=T0)
    assert (empty.queued, empty.running, empty.oldest_ready_wait_seconds) == (0, 0, 0.0)
    db.add(Job(name="scheduled", status=QUEUED, run_at=at(20)))
    db.commit()
    future = stats.active_queue(SqlQueueMonitor(db), now=T0)
    assert (future.queued, future.running, future.oldest_ready_wait_seconds) == (1, 0, 0.0)


def test_worker_check_reports_state(db, capsys):
    from app.core.time import now

    _schedule(db, "night_sync", 60, now() + dt.timedelta(seconds=30))
    assert jobs_worker.check() == 0 and "ok" in capsys.readouterr().out
    db.execute(delete(Schedule))
    _schedule(db, "night_sync", 60, now() - dt.timedelta(hours=1))
    assert jobs_worker.check() == 1 and "night_sync" in capsys.readouterr().out


def test_state_collector_exposes_queue_and_pdf(db, sql_counter):
    from app.core.time import now

    _schedule(db, "night_sync", 60, now() - dt.timedelta(hours=1))
    db.add_all([Job(name="waiting", status=QUEUED, run_at=now() - dt.timedelta(minutes=2)),
                Job(name="completed", status=DONE, run_at=now()),
                Job(name="failed", status=FAILED, run_at=now(), finished_at=now())])
    db.commit()
    with sql_counter() as queries:
        names = {m.name: m for m in StateCollector().collect()}
    assert queries["total"] == 3
    assert {"tt_jobs_schedule_lag_seconds", "tt_jobs_queue", "tt_jobs_failed_24h", "tt_jobs_overdue",
            "tt_jobs_oldest_ready_wait_seconds",
            "tt_pdf_available"} <= set(names)
    assert names["tt_jobs_overdue"].samples[0].value == 1
    assert names["tt_jobs_schedule_lag_seconds"].samples[0].labels == {"job": "night_sync"}
    assert {s.labels["status"]: s.value for s in names["tt_jobs_queue"].samples} == {"queued": 1, "running": 0}
    assert names["tt_jobs_oldest_ready_wait_seconds"].samples[0].value >= 120
    assert names["tt_jobs_failed_24h"].samples[0].value == 1
