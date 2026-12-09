"""Ветви воркера очереди задач (app/bootstrap/jobs_worker.py): оборот цикла со счётчиками,
главный цикл (оборот с ошибкой не роняет воркер, занятый оборот не ждёт), проверка живости
(просроченные расписания, штатный ok, база недоступна)."""
from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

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


# ── точка входа в процессе теста (subprocess-покрытие в отчёт не попадает) ────

def _exec_module_entry(monkeypatch, argv: list[str]) -> None:
    """Исполнить точку входа модуля в этом процессе: exec исходника с __name__ == "__main__".
    runpy тут не подходит — он исполняет код в отдельном namespace, и швы на модуль не действуют."""
    import pathlib

    monkeypatch.setattr(sys, "argv", argv)
    namespace = {"__name__": "__main__", "__package__": "app.bootstrap", "__file__": jobs_worker.__file__}
    source = pathlib.Path(jobs_worker.__file__).read_text(encoding="utf-8")
    exec(compile(source, jobs_worker.__file__, "exec"), namespace)  # noqa: S102


def test_module_entrypoint_check_mode_in_process(monkeypatch, capsys):
    """`--check` в точке входа: штатный выход с кодом живости очереди."""
    with pytest.raises(SystemExit) as exc:
        _exec_module_entry(monkeypatch, ["jobs_worker", "--check"])
    assert exc.value.code in (0, 1)
    assert "jobs:" in capsys.readouterr().out


def test_module_entrypoint_runs_main_in_process(monkeypatch, caplog):
    """Запуск без флага в точке входа исполняет main(): воркер стартует и останавливается."""
    import threading as real_threading

    _patch_main_init(monkeypatch)                    # wire/ensure_current/discover/sync
    monkeypatch.setattr(real_threading, "Event", _StopAfterWait)
    with caplog.at_level("INFO", logger="uvicorn.error"):
        _exec_module_entry(monkeypatch, ["jobs_worker"])
    messages = [r.message for r in caplog.records]
    assert any("воркер очереди запущен" in m for m in messages)
    assert any("воркер остановлен" in m for m in messages)
