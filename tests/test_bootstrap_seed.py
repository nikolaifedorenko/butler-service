"""Сид пустой базы без DEMO_SEED: ни демо-сотрудников, ни
демо-пароля — только справочники и admin с паролем из ADMIN_PASSWORD.

Отдельный процесс со своей базой PostgreSQL: настройки читаются один раз на процесс."""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = """
import os
from sqlalchemy import func, select
from app.main import init_db
from app.core.db import SessionLocal
from app.core.identity import User
from app.core.security import verify_password
from app.modules.people.adapters.orm import Employee
from app.modules.timesheet.adapters.orm import ShiftType
init_db()
with SessionLocal() as db:
    users = db.scalars(select(User)).all()
    print([u.username for u in users], db.scalar(select(func.count(Employee.id))),
          db.scalar(select(func.count(ShiftType.id))) > 0,
          verify_password(os.environ["DEMO_PASSWORD"], users[0].password_hash),
          verify_password(os.environ["ADMIN_PASSWORD"], users[0].password_hash))
"""


def _run(url, **env):
    full = {k: v for k, v in os.environ.items() if k not in ("DEMO_SEED", "ADMIN_PASSWORD")}
    full.update(DATABASE_URL=url, **env)
    return subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=full,
                          capture_output=True, text=True, timeout=120)


def test_empty_base_without_admin_password_refuses_to_start(fresh_database):
    r = _run(fresh_database)
    assert r.returncode != 0
    assert "ADMIN_PASSWORD" in r.stderr


def test_empty_base_gets_only_admin_from_env(fresh_database):
    r = _run(fresh_database, ADMIN_PASSWORD=secrets.token_hex(16))
    assert r.returncode == 0, r.stderr[-2000:]
    # только admin, ни одного сотрудника, словарь смен на месте, демо-пароль не подходит
    assert r.stdout.strip().splitlines()[-1] == "['admin'] 0 True False True"


def test_demo_requires_independent_admin_password(fresh_database):
    r=_run(fresh_database,DEMO_SEED="1",ADMIN_PASSWORD=os.environ["DEMO_PASSWORD"])
    assert r.returncode!=0 and "ADMIN_PASSWORD" in r.stderr
    r=_run(fresh_database,DEMO_SEED="1",ADMIN_PASSWORD=secrets.token_hex(16))
    assert r.returncode==0, r.stderr[-1000:]
    assert r.stdout.strip().endswith("True False True")
