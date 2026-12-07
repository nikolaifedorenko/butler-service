"""Ветви воркера очереди задач (app/bootstrap/jobs_worker.py): оборот цикла со счётчиками,
главный цикл (оборот с ошибкой не роняет воркер, занятый оборот не ждёт), проверка живости
(просроченные расписания, штатный ok, база недоступна)."""
from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace

from app.bootstrap import jobs_worker
from app.bootstrap import modules as boot_modules
from app.modules.jobs.application import queue, runner, schedule, stats


def test_run_once_returns_counters(monkeypatch):
    monkeypatch.setattr(boot_modules, "job_specs", lambda m: [])
    monkeypatch.setattr(boot_modules, "job_handlers", lambda m: {})
    monkeypatch.setattr(schedule, "tick", lambda db, specs: 2)
    monkeypatch.setattr(queue, "requeue_stale", lambda db: 1)
    monkeypatch.setattr(runner, "run_pending",
                        lambda *a, **k: SimpleNamespace(done=3, retried=4, failed=5))
    assert jobs_worker.run_once([]) == {"scheduled": 2, "requeued": 1, "done": 3,
                                        "retried": 4, "failed": 5}


class _StopAfterWait:
    """Событие остановки: первый wait() останавливает цикл."""

    def __init__(self):
        self._set = False

    def is_set(self) -> bool:
        return self._set

    def wait(self, _seconds: int) -> bool:
        self._set = True
        return True

    def set(self) -> None:
        self._set = True


def _patch_main_init(monkeypatch) -> None:
    from app.bootstrap import registry, schema_version

    monkeypatch.setattr(registry, "wire", lambda: None)
    monkeypatch.setattr(schema_version, "ensure_current", lambda: None)
    monkeypatch.setattr(boot_modules, "discover", lambda: [])
    monkeypatch.setattr(schedule, "sync", lambda db, specs: None)
    monkeypatch.setattr(jobs_worker, "threading", SimpleNamespace(Event=_StopAfterWait))


def test_main_loop_survives_failing_turn(monkeypatch, caplog):
    """Оборот цикла с ошибкой: воркер пишет в журнал и продолжает; незанят — засыпает и выходит."""

    def boom(*a, **k):
        raise RuntimeError("оборот сломан")

    _patch_main_init(monkeypatch)
    monkeypatch.setattr(jobs_worker, "run_once", boom)
    with caplog.at_level("ERROR", logger="uvicorn.error"):
        jobs_worker.main()
    assert any("оборот цикла" in r.message for r in caplog.records)


def test_main_loop_busy_turn_does_not_sleep(monkeypatch):
    """Занятый оборот (есть done) не засыпает; следующий падает — цикл завершается."""
    calls = {"n": 0}

    def turn(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"done": 1, "retried": 0, "failed": 0}
        raise RuntimeError("второй оборот сломан")

    _patch_main_init(monkeypatch)
    monkeypatch.setattr(jobs_worker, "run_once", turn)
    jobs_worker.main()
    assert calls["n"] == 2


def test_check_overdue_schedules(monkeypatch, capsys):
    monkeypatch.setattr(stats, "overdue", lambda db: ["night_report", "sync"])
    assert jobs_worker.check() == 1
    assert "просрочено" in capsys.readouterr().out

    monkeypatch.setattr(stats, "overdue", lambda db: [])
    assert jobs_worker.check() == 0
    assert "jobs: ok" in capsys.readouterr().out


def test_check_database_down(monkeypatch, capsys):
    def boom():
        raise RuntimeError("сеть недоступна")

    monkeypatch.setattr("app.core.db.SessionLocal", lambda: boom())
    assert jobs_worker.check() == 1
    assert "проверка не удалась" in capsys.readouterr().out


# ── точка входа модуля ───────────────────────────────────────────────────────

def _run_module(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ,
           "DATABASE_URL": "postgresql+psycopg2://postgres:dev@127.0.0.1:1/none"}
    return subprocess.run([sys.executable, "-m", "app.bootstrap.jobs_worker", *args],
                          capture_output=True, text=True, env=env, timeout=120)


def test_module_entry_check_mode():
    """`python -m app.bootstrap.jobs_worker --check` — живость по недоступной базе: 1."""
    r = _run_module("--check")
    assert r.returncode == 1
    assert "проверка не удалась" in r.stdout


def test_module_entry_runs_main_against_dead_database():
    """Запуск без флага исполняет main(): воркер падает на недоступной базе (не 0)."""
    r = _run_module()
    assert r.returncode != 0
