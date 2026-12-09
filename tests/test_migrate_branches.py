"""Ветви шага миграции (app/bootstrap/migrate.py): main() инициализирует схему и пишет
в журнал, точка входа модуля выполняет миграции на свежей базе."""
from __future__ import annotations

import os
import subprocess
import sys


def test_main_runs_init_db_and_logs(monkeypatch, caplog):
    from app.bootstrap import migrate

    called: dict = {}
    monkeypatch.setattr("app.main.init_db", lambda: called.setdefault("init", True))
    with caplog.at_level("INFO", logger="uvicorn.error"):
        migrate.main()
    assert "init" in called
    assert any("migrate:" in r.message for r in caplog.records)


def test_module_entrypoint_migrates_fresh_database(fresh_database):
    env = {**os.environ, "DATABASE_URL": fresh_database, "DEMO_SEED": "0",
           "ADMIN_PASSWORD": "migrate-test-pass"}
    r = subprocess.run([sys.executable, "-m", "app.bootstrap.migrate"], env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "migrate: схема и справочники готовы" in r.stderr + r.stdout


def test_module_entrypoint_in_process(monkeypatch):
    """Точка входа в процессе теста: main() выполняется. Subprocess-покрытие
    в отчёт CI не попадает — исполнение перенесено в процесс (exec с __main__)."""
    import pathlib

    from app.bootstrap import migrate

    called: dict = {}
    monkeypatch.setattr("app.main.init_db", lambda: called.setdefault("init", True))
    monkeypatch.setattr(sys, "argv", ["migrate"])
    namespace = {"__name__": "__main__", "__package__": "app.bootstrap", "__file__": migrate.__file__}
    exec(compile(pathlib.Path(migrate.__file__).read_text(encoding="utf-8"), migrate.__file__, "exec"),
         namespace)  # noqa: S102
    assert "init" in called


def test_migrations_round_trip_in_process(fresh_database, monkeypatch):
    """Все миграции alembic — вверх до head и вниз до base — в процессе теста.
    Subprocess-прогон в отчёт покрытия не попадает, а тела миграций критичны:
    каждая ревизия должна разворачиваться и откатываться на чистой базе."""
    from alembic import command
    from sqlalchemy import create_engine

    import app.core.db as core_db
    from app.bootstrap import schema_version

    monkeypatch.setattr(core_db, "engine", create_engine(fresh_database))
    cfg = schema_version.config()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
