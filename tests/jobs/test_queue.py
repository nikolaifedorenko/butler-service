"""Очередь задач (ADR-0013, §6): взятие без гонок, повторы с паузой, зависшие, расписание, исполнитель."""
from __future__ import annotations

import datetime as dt
import json
import signal
from threading import Event

import pytest
from sqlalchemy import delete, event, select

from app.core.db import SessionLocal
from app.core.manifest import JobSpec
from app.modules.jobs.adapters.orm import DONE, FAILED, QUEUED, RUNNING, Job, Schedule
from app.modules.jobs.adapters.queue import SqlQueueStore, SqlWorkerSessions
from app.modules.jobs.adapters.schedule import SqlScheduleStore
from app.modules.jobs.application import queue, runner, schedule
from app.modules.jobs.domain.retry import retry_delay

T0 = dt.datetime(2030, 1, 1, 12, 0, tzinfo=dt.UTC)


def at(seconds: float = 0) -> dt.datetime:
    return T0 + dt.timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def _clean_queue(db):
    def wipe():
        db.rollback()
        db.execute(delete(Job))
        db.execute(delete(Schedule))
        db.commit()
    wipe()
    yield
    wipe()


def _job(db, job_id: int) -> Job:
    db.expire_all()
    return db.get(Job, job_id)


# ── пауза перед повтором ────────────────────────────────────────────────────

def test_retry_delay_doubles_and_is_capped():
    assert [retry_delay(n, base=30, cap=3600) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert retry_delay(50, base=30, cap=3600) == 3600
    with pytest.raises(ValueError):
        retry_delay(0)


# ── очередь ─────────────────────────────────────────────────────────────────

def test_claim_takes_earliest_ready_job_and_marks_it_running(db):
    late = queue.enqueue(SqlQueueStore(db), "a", run_at=at(60))
    first = queue.enqueue(SqlQueueStore(db), "a", {"x": 1}, run_at=at(-60))
    queue.enqueue(SqlQueueStore(db), "a", run_at=at(-30))
    taken = queue.claim_next(SqlQueueStore(db), now=at(0), lease_seconds=100)
    assert (taken.id, taken.payload, taken.attempts) == (first, {"x": 1}, 1)
    job = _job(db, first)
    assert job.status == RUNNING and job.locked_until == at(100) and job.started_at == at(0)
    assert _job(db, late).status == QUEUED                      # срок ещё не наступил


def test_claim_returns_none_when_nothing_is_ready(db):
    queue.enqueue(SqlQueueStore(db), "a", run_at=at(60))
    assert queue.claim_next(SqlQueueStore(db), now=at(0)) is None


def test_two_sessions_never_take_the_same_job(db):
    """Первый воркер ещё не зафиксировал взятие — второй пропускает занятую строку, а не ждёт её."""
    one = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-10))
    two = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-5))
    with SessionLocal() as s1, SessionLocal() as s2:
        a = queue.claim_next(SqlQueueStore(s1), now=at(0), commit=False)
        b = queue.claim_next(SqlQueueStore(s2), now=at(0), commit=False)
        assert {a.id, b.id} == {one, two}
        assert queue.claim_next(SqlQueueStore(s2), now=at(0), commit=False) is None      # свободных больше нет
        s1.rollback()
        s2.rollback()


def test_finish_marks_done(db):
    job_id = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1))
    taken = queue.claim_next(SqlQueueStore(db), now=at(0), lease_seconds=5)
    assert queue.finish(SqlQueueStore(db), taken, now=at(5))
    assert not queue.finish(SqlQueueStore(db), taken, now=at(6))
    job = _job(db, job_id)
    assert job.status == DONE and job.finished_at == at(5) and job.locked_until is None


def test_failed_attempt_returns_job_to_queue_with_pause_until_attempts_run_out(db):
    job_id = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1), max_attempts=3)
    taken = queue.claim_next(SqlQueueStore(db), now=at(0))
    assert queue.fail(SqlQueueStore(db), taken, "сбой 1", now=at(0), base_delay=30) == QUEUED
    assert queue.fail(SqlQueueStore(db), taken, "повтор записи", now=at(1)) is None
    job = _job(db, job_id)
    assert job.run_at == at(30) and job.last_error == "сбой 1" and job.attempts == 1
    assert queue.claim_next(SqlQueueStore(db), now=at(10)) is None                 # пауза ещё идёт
    taken = queue.claim_next(SqlQueueStore(db), now=at(31))
    assert queue.fail(SqlQueueStore(db), taken, "сбой 2", now=at(31), base_delay=30) == QUEUED
    assert _job(db, job_id).run_at == at(31 + 60)                  # пауза удвоилась
    taken = queue.claim_next(SqlQueueStore(db), now=at(100))
    assert queue.fail(SqlQueueStore(db), taken, "сбой 3", now=at(100)) == FAILED
    assert _job(db, job_id).finished_at == at(100)


def test_permanent_failure_skips_remaining_attempts(db):
    queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1), max_attempts=5)
    taken = queue.claim_next(SqlQueueStore(db), now=at(0))
    assert queue.fail(SqlQueueStore(db), taken, "нет обработчика", now=at(0), permanent=True) == FAILED


def test_stale_running_jobs_return_to_queue_or_fail(db):
    retry = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1), max_attempts=2)
    last = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1), max_attempts=1)
    queue.claim_next(SqlQueueStore(db), now=at(0), lease_seconds=60)
    queue.claim_next(SqlQueueStore(db), now=at(0), lease_seconds=60)
    assert queue.requeue_stale(SqlQueueStore(db), now=at(30)) == 0                 # срок захвата не вышел
    assert queue.requeue_stale(SqlQueueStore(db), now=at(61)) == 2
    assert _job(db, retry).status == QUEUED and _job(db, last).status == FAILED
    assert _job(db, retry).last_error == queue.STALE_ERROR


# ── расписание ──────────────────────────────────────────────────────────────

SPECS = [JobSpec("night_sync", "x:y", every_seconds=60, max_attempts=2), JobSpec("on_demand", "x:z")]


def test_sync_adds_changes_and_disables_schedules(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at(0))
    rows = {r.name: r for r in db.scalars(select(Schedule))}
    assert set(rows) == {"night_sync"} and rows["night_sync"].next_run_at == at(0)   # без периода — не по расписанию
    schedule.sync(SqlScheduleStore(db), [JobSpec("night_sync", "x:y", every_seconds=120)], now=at(10))
    db.expire_all()
    assert db.get(Schedule, "night_sync").every_seconds == 120
    schedule.sync(SqlScheduleStore(db), [], now=at(20))
    db.expire_all()
    assert db.get(Schedule, "night_sync").enabled is False


def test_tick_enqueues_due_schedule_once_and_moves_next_run(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at(0))
    assert schedule.tick(SqlScheduleStore(db), SPECS, now=at(0)) == 1
    job = db.scalars(select(Job)).one()
    assert (job.name, job.schedule_name, job.max_attempts, job.status) == ("night_sync", "night_sync", 2, QUEUED)
    db.expire_all()
    sched = db.get(Schedule, "night_sync")
    assert sched.last_run_at == at(0) and sched.next_run_at == at(60)
    assert schedule.tick(SqlScheduleStore(db), SPECS, now=at(30)) == 0                 # срок не наступил


def test_unfinished_schedule_job_is_not_duplicated(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at(0))
    schedule.tick(SqlScheduleStore(db), SPECS, now=at(0))
    assert schedule.tick(SqlScheduleStore(db), SPECS, now=at(61)) == 0                 # прошлая ещё в очереди
    assert len(list(db.scalars(select(Job)))) == 1
    taken = queue.claim_next(SqlQueueStore(db), now=at(62))
    queue.finish(SqlQueueStore(db), taken, now=at(63))
    assert schedule.tick(SqlScheduleStore(db), SPECS, now=at(125)) == 1                # прошлая закончена — новая можно
    assert len(list(db.scalars(select(Job)))) == 2


def test_disabled_schedule_is_skipped(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at(0))
    schedule.sync(SqlScheduleStore(db), [], now=at(1))
    assert schedule.tick(SqlScheduleStore(db), SPECS, now=at(100)) == 0


# ── исполнитель ─────────────────────────────────────────────────────────────

def test_runner_runs_handlers_and_marks_results(db):
    seen: list[dict] = []
    ok = queue.enqueue(SqlQueueStore(db), "ok", {"n": 1}, run_at=at(-1))
    bad = queue.enqueue(SqlQueueStore(db), "bad", run_at=at(-1), max_attempts=1)
    unknown = queue.enqueue(SqlQueueStore(db), "ghost", run_at=at(-1), max_attempts=5)

    def boom(_db, _payload):
        raise RuntimeError("не вышло")
    report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"ok": lambda _db, p: seen.append(p), "bad": boom}, now=lambda: at(0))
    assert (report.done, report.failed, report.retried) == (1, 2, 0)
    assert seen == [{"n": 1}]
    assert _job(db, ok).status == DONE
    assert _job(db, bad).status == FAILED and "RuntimeError: не вышло" in _job(db, bad).last_error
    assert _job(db, unknown).status == FAILED and "нет обработчика" in _job(db, unknown).last_error


def test_runner_retries_a_failing_handler_with_pause(db):
    job_id = queue.enqueue(SqlQueueStore(db), "flaky", run_at=at(-1), max_attempts=3)

    def flaky(_db, _payload):
        raise ValueError("временно")
    report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"flaky": flaky}, now=lambda: at(0))
    assert (report.done, report.retried, report.failed) == (0, 1, 0)
    assert _job(db, job_id).status == QUEUED and _job(db, job_id).run_at == at(30)
    assert runner.run_pending(SqlWorkerSessions(SessionLocal), {"flaky": flaky}, now=lambda: at(10)).ran == 0     # пауза


@pytest.mark.parametrize("handler_fails", [False, True], ids=["finish", "fail"])
@pytest.mark.parametrize("recovery", ["expired", "queued", "claimed"])
def test_runner_ignores_a_result_after_its_lease_expires(db, handler_fails, recovery):
    job_id = queue.enqueue(SqlQueueStore(db), "slow", run_at=at(-1))
    moment = at(0)
    successor = None

    def slow(_db, _payload):
        nonlocal moment, successor
        moment = at(2)
        with SessionLocal() as second_worker:
            if recovery != "expired":
                queue.requeue_stale(SqlQueueStore(second_worker), now=moment)
            if recovery == "claimed":
                successor = queue.claim_next(SqlQueueStore(second_worker), now=moment, lease_seconds=30)
        if handler_fails:
            raise RuntimeError("ошибка прежнего воркера")

    report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"slow": slow}, now=lambda: moment, limit=1, lease_seconds=1)
    job = _job(db, job_id)
    if recovery == "expired":
        expected = (RUNNING, 1, at(1), at(-1), "")
    elif recovery == "queued":
        expected = (QUEUED, 1, None, at(2), queue.STALE_ERROR)
    else:
        assert (successor.id, successor.attempts) == (job_id, 2)
        expected = (RUNNING, 2, at(32), at(2), queue.STALE_ERROR)
    assert (job.status, job.attempts, job.locked_until, job.run_at, job.last_error) == expected
    assert job.finished_at is None
    assert report.ran == 0


def test_failed_handler_rolls_back_its_own_writes(db):
    marker = queue.enqueue(SqlQueueStore(db), "writer", run_at=at(-1), max_attempts=1)

    def writer(handler_db, _payload):
        handler_db.add(Job(name="side-effect", payload={}))
        handler_db.flush()
        raise RuntimeError("после записи")
    runner.run_pending(SqlWorkerSessions(SessionLocal), {"writer": writer}, now=lambda: at(0))
    assert _job(db, marker).status == FAILED
    assert db.scalars(select(Job).where(Job.name == "side-effect")).first() is None


def test_expired_attempt_rolls_back_writes_after_another_worker_finishes(db):
    job_id = queue.enqueue(SqlQueueStore(db), "work", run_at=at(-1))
    moment = at(0)

    def save_effect(session, _payload):
        session.add(Job(name="effect", payload={}, run_at=at(100)))

    def expired_worker(session, payload):
        nonlocal moment
        save_effect(session, payload)
        session.flush()
        moment = at(2)
        with SessionLocal() as second_worker:
            assert queue.requeue_stale(SqlQueueStore(second_worker), now=moment) == 1
        retry = runner.run_pending(SqlWorkerSessions(SessionLocal), {"work": save_effect}, now=lambda: moment, limit=1)
        assert retry.done == 1

    report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"work": expired_worker}, now=lambda: moment,
                                lease_seconds=1, limit=1)
    assert report.ran == 0
    job = _job(db, job_id)
    assert (job.status, job.attempts) == (DONE, 2)
    assert len(list(db.scalars(select(Job).where(Job.name == "effect")))) == 1


def test_worker_retries_if_commit_of_result_and_job_fails(db, caplog):
    job_id = queue.enqueue(SqlQueueStore(db), "work", run_at=at(-1))

    def save_effect(session, _payload):
        session.add(Job(name="effect", payload={}, run_at=at(100)))

        def fail_completion_commit(handler_session):
            status = handler_session.scalar(select(Job.status).where(Job.id == job_id))
            if status == DONE:
                raise RuntimeError("сбой фиксации результата")

        event.listen(session, "before_commit", fail_completion_commit, once=True)

    caplog.set_level("INFO", logger="uvicorn.error")
    report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"work": save_effect}, now=lambda: at(0))
    assert (report.done, report.retried, report.failed) == (0, 1, 0)
    job = _job(db, job_id)
    assert (job.status, job.attempts, job.run_at) == (QUEUED, 1, at(30))
    assert "сбой фиксации результата" in job.last_error
    assert db.scalar(select(Job).where(Job.name == "effect")) is None
    results = [json.loads(entry.message) for entry in caplog.records if entry.message.startswith("{")]
    assert not any(result.get("status") == DONE for result in results)


def test_expired_night_sync_rolls_back_report_creation_and_closure(db, monkeypatch):
    from app.modules.night.application import jobs, night
    from app.modules.night.application.catalog import NightReport

    current = dt.date(2030, 1, 1)
    previous = current - dt.timedelta(days=1)
    monkeypatch.setattr(night, "current_shift_date", lambda: current)
    monkeypatch.setattr(night, "local_now", lambda: night.shift_start(current) + dt.timedelta(hours=1))
    monkeypatch.setattr(night, "BACKFILL_DAYS", 0)
    report = NightReport(date=previous)
    db.add(report)
    db.commit()
    report_id = report.id
    queue.enqueue(SqlQueueStore(db), "night_sync", run_at=at(-1))
    moment = at(0)

    def expired_sync(session, payload):
        nonlocal moment
        result = jobs.sync_reports_job(session, payload)
        assert current.isoformat() in result["created"]
        assert previous.isoformat() in result["closed"]
        moment = at(2)

    try:
        counts = runner.run_pending(SqlWorkerSessions(SessionLocal), {"night_sync": expired_sync}, now=lambda: moment,
                                    limit=1, lease_seconds=1)
        assert counts.ran == 0
        db.expire_all()
        assert db.scalar(select(NightReport).where(NightReport.date == current)) is None
        assert db.get(NightReport, report_id).status == "open"
    finally:
        for saved in db.scalars(select(NightReport).where(NightReport.date.in_([previous, current]))):
            db.delete(saved)
        db.commit()


def test_worker_log_distinguishes_timed_out_attempt_from_persisted_result(db, caplog):
    job_id = queue.enqueue(SqlQueueStore(db), "slow", {"secret": "excluded-from-log"}, run_at=at(-1))
    moment = at(0)

    def before_retry(_db, _payload):
        nonlocal moment
        moment = at(2)
        with SessionLocal() as control:
            assert queue.requeue_stale(SqlQueueStore(control), now=moment) == 1
        assert runner.run_pending(SqlWorkerSessions(SessionLocal), {"slow": lambda *_: None}, now=lambda: moment).done == 1

    caplog.set_level("INFO", logger="uvicorn.error")
    assert runner.run_pending(
        SqlWorkerSessions(SessionLocal), {"slow": before_retry}, now=lambda: moment, lease_seconds=1, limit=1,
    ).ran == 0
    assert _job(db, job_id).status == DONE
    events = [json.loads(entry.message) for entry in caplog.records if entry.message.startswith("{")]
    tracked = [event for event in events if event.get("job_id") == job_id]
    assert [(e["event"], e["attempt"], e.get("status")) for e in tracked] == [
        ("job_claimed", 1, RUNNING),
        ("job_lease_expired", 1, QUEUED),
        ("job_claimed", 2, RUNNING),
        ("job_finished", 2, DONE),
        ("job_result_ignored", 1, None),
    ]
    assert "excluded-from-log" not in caplog.text


def test_job_result_is_logged_only_after_commit(db, caplog):
    job_id = queue.enqueue(SqlQueueStore(db), "a", run_at=at(-1))
    claim = queue.claim_next(SqlQueueStore(db), now=at(0))
    assert claim is not None

    def fail_commit(_session):
        raise RuntimeError("искусственная ошибка коммита")

    event.listen(db, "before_commit", fail_commit, once=True)
    caplog.set_level("INFO", logger="uvicorn.error")
    with pytest.raises(RuntimeError, match="ошибка коммита"):
        queue.finish(SqlQueueStore(db), claim, now=at(1))
    assert not db.in_transaction()
    assert _job(db, job_id).status == RUNNING
    assert "job_finished" not in caplog.text


def test_scheduled_job_runs_through_worker_cycle(db):
    """Расписание → очередь → обработчик: один оборот воркера."""
    from app.bootstrap.jobs_worker import run_once
    from app.core.manifest import ModuleManifest

    calls: list[int] = []
    from tests.jobs import handlers
    handlers.CALLS = calls
    manifest = ModuleManifest(name="t", title="t", order=1,
                              jobs=(JobSpec("tick_job", "tests.jobs.handlers:record", every_seconds=60),))
    schedule.sync(SqlScheduleStore(db), manifest.jobs, now=dt.datetime.now(dt.UTC))
    counts = run_once([manifest])
    assert counts["scheduled"] == 1 and counts["done"] == 1 and calls == [1]


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_worker_finishes_current_job_before_stopping(db, monkeypatch, stop_signal):
    from app.bootstrap import jobs_worker, modules, registry, schema_version
    from app.core.manifest import ModuleManifest
    from tests.jobs import handlers

    due = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    first = queue.enqueue(SqlQueueStore(db), "work", {"number": 1}, run_at=due)
    second = queue.enqueue(SqlQueueStore(db), "work", {"number": 2}, run_at=due)
    manifest = ModuleManifest(name="t", title="t", order=1,
                              jobs=(JobSpec("work", "tests.jobs.handlers:record"),))
    signal_handlers = {}
    seen = []

    def receive_stop(_db, payload):
        if payload["number"] == 1:
            signal_handlers[stop_signal](stop_signal, None)
        seen.append(payload["number"])

    monkeypatch.setattr(registry, "wire", lambda: None)
    monkeypatch.setattr(schema_version, "ensure_current", lambda: None)
    monkeypatch.setattr(modules, "discover", lambda: [manifest])
    monkeypatch.setattr(jobs_worker.signal, "signal", signal_handlers.__setitem__)
    monkeypatch.setattr(handlers, "record", receive_stop)

    jobs_worker.main()

    assert seen == [1]
    assert (_job(db, first).status, _job(db, first).attempts) == (DONE, 1)
    assert (_job(db, second).status, _job(db, second).attempts) == (QUEUED, 0)

    assert jobs_worker.run_once([manifest])["done"] == 1
    assert seen == [1, 2]
    assert (_job(db, second).status, _job(db, second).attempts) == (DONE, 1)


def test_worker_leaves_job_queued_when_stopped_during_claim_query(db):
    job_id = queue.enqueue(SqlQueueStore(db), "work", run_at=at(-1))
    stop = Event()
    seen = []

    def stop_after_claim_query(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "FOR UPDATE SKIP LOCKED" in statement:
            stop.set()

    event.listen(db.bind, "after_cursor_execute", stop_after_claim_query)
    try:
        report = runner.run_pending(SqlWorkerSessions(SessionLocal), {"work": lambda *_: seen.append(job_id)},
                                    now=lambda: at(0), stop_requested=stop.is_set)
    finally:
        event.remove(db.bind, "after_cursor_execute", stop_after_claim_query)

    assert stop.is_set()
    assert seen == [] and report.ran == 0
    job = _job(db, job_id)
    assert (job.status, job.attempts, job.locked_until) == (QUEUED, 0, None)


def test_uncommitted_enqueue_is_private_and_rollback_discards_it(db):
    store = SqlQueueStore(db)
    job_id = queue.enqueue(store, "assignment", {"task": 1}, run_at=at(-1), commit=False)
    assert db.get(Job, job_id).status == QUEUED
    with SessionLocal() as observer:
        assert observer.get(Job, job_id) is None
        db.rollback()
        assert observer.get(Job, job_id) is None
    assert db.get(Job, job_id) is None


def test_schedule_tick_skips_locked_schedule_and_runs_after_rollback(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at())
    with SessionLocal() as owner, SessionLocal() as worker:
        assert SqlScheduleStore(owner).lock_due(at())
        assert schedule.tick(SqlScheduleStore(worker), SPECS, now=at()) == 0
        owner.rollback()
        assert schedule.tick(SqlScheduleStore(worker), SPECS, now=at()) == 1


def test_failed_enqueue_rolls_back_flush(db):
    def fail_commit(_session):
        raise RuntimeError("Сбой постановки")

    event.listen(db, "before_commit", fail_commit, once=True)
    with pytest.raises(RuntimeError, match="Сбой постановки"):
        queue.enqueue(SqlQueueStore(db), "uncommitted")
    assert not db.in_transaction()
    assert db.scalar(select(Job.id)) is None


def test_tick_rollback_preserves_due_time_and_releases_schedule(db):
    schedule.sync(SqlScheduleStore(db), SPECS, now=at())

    def fail_commit(_session):
        raise RuntimeError("Сбой расписания")

    event.listen(db, "before_commit", fail_commit, once=True)
    with pytest.raises(RuntimeError, match="Сбой расписания"):
        schedule.tick(SqlScheduleStore(db), SPECS, now=at())
    assert not db.in_transaction()
    with SessionLocal() as other:
        assert other.scalar(select(Job.id)) is None
        assert schedule.tick(SqlScheduleStore(other), SPECS, now=at()) == 1


@pytest.mark.parametrize("commit", [False, True])
def test_stopped_claim_releases_lock_without_advancing_attempt(db, commit):
    job_id = queue.enqueue(SqlQueueStore(db), "stopped", run_at=at())
    assert queue.claim_next(SqlQueueStore(db), now=at(), commit=commit, stop_requested=lambda: True) is None
    assert not db.in_transaction()
    with SessionLocal() as other:
        job = queue.claim_next(SqlQueueStore(other), now=at())
        assert job is not None and job.id == job_id and job.attempts == 1
