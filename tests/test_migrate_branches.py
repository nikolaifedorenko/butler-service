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
