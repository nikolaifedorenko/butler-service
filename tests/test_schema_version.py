"""Версия схемы: ревизии Alembic совпадают с моделями, шаг migrate готовит пустую базу,
воркер без миграций останавливается на неготовой схеме."""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, insert, select
from sqlalchemy.exc import IntegrityError

from tests.conftest import rows, run_migrate

ROOT = Path(__file__).resolve().parents[1]


def _head() -> str:
    from alembic.script import ScriptDirectory

    from app.bootstrap.schema_version import config

    return ScriptDirectory.from_config(config()).get_current_head()


def test_models_match_migrations(db):
    """Модели совпадают со схемой из ревизий: изменение модели без ревизии Alembic
    (alembic revision --autogenerate) роняет этот тест."""
    from alembic import command
    from alembic.migration import MigrationContext

    from app.bootstrap.schema_version import config
    from app.core.db import engine

    with engine.connect() as con:
        assert MigrationContext.configure(con).get_current_revision() == _head()
    command.check(config())


def test_migrate_command_prepares_empty_base(fresh_database):
    """`python -m app.bootstrap.migrate` — отдельный шаг деплоя — доводит пустую базу до head,
    вставляет справочные строки и создаёт администратора из ADMIN_PASSWORD."""
    r = run_migrate(fresh_database, ADMIN_PASSWORD="admin-pass-123")
    assert r.returncode == 0, r.stderr[-2000:]
    assert rows(fresh_database, "SELECT version_num FROM alembic_version") == [(_head(),)]
    assert rows(fresh_database, "SELECT role FROM users WHERE username = 'admin'") == [("admin",)]
    roles = {code for (code,) in rows(fresh_database, "SELECT code FROM roles")}
    assert roles == {"admin", "manager", "supervisor", "employee", "mgmt_view", "occupancy"}
    assert rows(fresh_database, "SELECT id FROM stays_settings") == [(1,)]
    assert rows(fresh_database, "SELECT status FROM fund_versions") == [("published",)]


def test_deferred_carry_rejects_exact_duplicate(db):
    """База запрещает хранить один и тот же блок переноса дважды."""
    from app.modules.people.models import Employee
    from app.modules.timesheet.adapters.orm import DeferredCarry

    period = dt.date(2030, 1, 1)          # за пределами демо-периодов: никто не читает
    emp_id = db.scalar(select(Employee.id).limit(1))
    row = DeferredCarry(employee_id=emp_id, period_start=period,
                        source_day=dt.date(2029, 12, 31), tariff="ДЯ", minutes=60)
    db.add(row)
    db.flush()
    db.add(DeferredCarry(employee_id=emp_id, period_start=period,
                         source_day=dt.date(2029, 12, 31), tariff="ДЯ", minutes=60))
    with pytest.raises(IntegrityError) as err:
        db.flush()
    assert err.value.orig.pgcode == "23505"


def test_migrate_preserves_distinct_deferred_carry_blocks(fresh_database):
    """Обновление с 0001 сохраняет разные блоки и удаляет только точные дубли."""
    from app.modules.people.models import Employee
    from app.modules.timesheet.adapters.orm import DeferredCarry

    upgrade = ("from alembic import command; from app.bootstrap.schema_version import config; "
               "command.upgrade(config(), '0001')")
    env = {**os.environ, "DATABASE_URL": fresh_database}
    r = subprocess.run([sys.executable, "-c", upgrade], env=env, cwd=ROOT, capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]

    engine = create_engine(fresh_database)
    period_start = dt.date(2030, 1, 1)
    source_day = dt.date(2029, 12, 31)
    try:
        with engine.begin() as con:
            employee_id = con.scalar(insert(Employee.__table__).values(full_name="Deferred carry migration")
                                     .returning(Employee.id))
            carry = dict(employee_id=employee_id, period_start=period_start, source_day=source_day,
                         tariff="ДЯ", minutes=60)
            con.execute(insert(DeferredCarry.__table__), [
                dict(carry, id=3),
                dict(carry, id=1),
                dict(carry, id=2, minutes=120),
            ])
    finally:
        engine.dispose()

    r = run_migrate(fresh_database, ADMIN_PASSWORD="admin-pass-123")
    assert r.returncode == 0, r.stderr[-2000:]
    assert rows(fresh_database, "SELECT id, employee_id, period_start, source_day, tariff, minutes "
                                "FROM deferred_carry ORDER BY id") == [
        (1, employee_id, period_start, source_day, "ДЯ", 60),
        (2, employee_id, period_start, source_day, "ДЯ", 120),
    ]


def test_job_failure_index_migration_preserves_queue_history(fresh_database, monkeypatch):
    from alembic import command

    from app.bootstrap.schema_version import config
    from app.core import db as core_db
    from app.modules.jobs.adapters.orm import FAILED, Job

    index = "SELECT to_regclass('ix_jobs_queue_failed_at')::text"
    previous = "0009_job_correlation"
    engine = create_engine(fresh_database)
    monkeypatch.setattr(core_db, "engine", engine)
    try:
        cfg = config()
        command.upgrade(cfg, previous)
        with engine.begin() as con:
            con.execute(insert(Job.__table__).values(name="previous_failure", status=FAILED,
                                                    finished_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
                                                    last_error="previous error"))
        assert rows(fresh_database, index) == [(None,)]

        for migrate, revision, expected_index in (
            (command.upgrade, "head", "ix_jobs_queue_failed_at"),
            (command.downgrade, previous, None),
            (command.upgrade, "head", "ix_jobs_queue_failed_at"),
        ):
            migrate(cfg, revision)
            assert rows(fresh_database, index) == [(expected_index,)]
            assert rows(fresh_database, "SELECT name, status, last_error FROM jobs_queue") == [
                ("previous_failure", FAILED, "previous error")]
    finally:
        engine.dispose()


def test_worker_without_migrate_stops_on_stale_schema(fresh_database):
    """MIGRATE_ON_START=0: воркер не мигрирует, а на неготовой схеме останавливается с
    подсказкой про шаг migrate; после migrate молчит."""
    check = "from app.bootstrap import schema_version; schema_version.ensure_current()"
    env = {**os.environ, "DATABASE_URL": fresh_database}

    r = subprocess.run([sys.executable, "-c", check], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and "app.bootstrap.migrate" in r.stderr, r.stderr[-800:]

    assert run_migrate(fresh_database, ADMIN_PASSWORD="admin-pass-123").returncode == 0
    r = subprocess.run([sys.executable, "-c", check], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]


def test_security_upgrade_preserves_owner_and_history(fresh_database, monkeypatch):
    """Единственный администратор без карточки. Старый сеанс не подтверждает второй фактор."""
    from secrets import token_urlsafe

    from alembic import command
    from sqlalchemy.orm import Session

    from app.bootstrap.schema_version import config
    from app.core import db as core_db
    from app.core.security import hash_password, token_digest
    from app.core.sessions import find_session

    engine = create_engine(fresh_database)
    monkeypatch.setattr(core_db, "engine", engine)
    token = token_urlsafe()
    owners = "SELECT id, username, role, employee_id, password_hash FROM users ORDER BY id"
    # При старте синхронизация штатно создаёт новые смены от первой даты истории.
    # Сверяем все исходные записи по их первичным ключам.
    reports = "SELECT id, date, shift_label, status, close_reason, result FROM night_reports ORDER BY id"
    try:
        command.upgrade(config(), "0010_job_failed_at")
        with engine.begin() as con:
            con.exec_driver_sql(
                "INSERT INTO users (username, password_hash, role, is_active, created_at) "
                "VALUES ('admin', %s, 'admin', true, now())", (hash_password(token_urlsafe()),))
            con.exec_driver_sql(
                "INSERT INTO user_sessions (user_id, token_hash, impersonated, created_at, expires_at) "
                "SELECT id, %s, false, now(), now() + interval '1 hour' FROM users", (token_digest(token),))
            con.exec_driver_sql(
                "INSERT INTO night_reports (date, shift_label, status, close_reason, result, cars_step_done, created_at) "
                "VALUES (CURRENT_DATE - 2, 'Ночь', 'closed', 'manual', 'ok', true, now())")
        original = rows(fresh_database, owners), rows(fresh_database, reports)
        for _ in range(2):
            result = run_migrate(fresh_database)
            assert result.returncode == 0, result.stderr[-800:]
            assert rows(fresh_database, owners) == original[0]
            assert set(original[1]).issubset(rows(fresh_database, reports))
            assert rows(fresh_database, "SELECT user_id, activated FROM owner_recovery") == [(original[0][0][0], False)]
            assert not rows(fresh_database, "SELECT 1 FROM factor_challenges")
            with Session(engine) as db:
                assert find_session(db, token) is None
    finally:
        engine.dispose()


def test_policy_upgrade_preserves_users(fresh_database, monkeypatch):
    from alembic import command
    from sqlalchemy import text

    from app.bootstrap.schema_version import config
    from app.core import db as core_db

    engine = create_engine(fresh_database)
    monkeypatch.setattr(core_db, "engine", engine)
    try:
        cfg = config()
        command.upgrade(cfg, "0010_job_failed_at")
        with engine.begin() as con:
            con.execute(text("INSERT INTO users(username,password_hash,role,is_active,created_at) "
                             "VALUES ('old','oldhash','admin',true,now())"))
        [(before,)] = rows(fresh_database, "SELECT now()")
        command.upgrade(cfg, "0011_security_policy")
        [(stored, changed)] = rows(fresh_database, "SELECT password_hash,password_changed_at FROM users")
        [(after,)] = rows(fresh_database, "SELECT now()")
        assert stored == "oldhash" and before <= changed <= after
        command.downgrade(cfg, "0010_job_failed_at")
        assert rows(fresh_database, "SELECT password_hash FROM users") == [("oldhash",)]
    finally:
        engine.dispose()
