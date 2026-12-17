"""Консоль владельца на отдельной пустой базе. Ввод и вывод остаются в памяти теста."""

import runpy
import secrets
import sys
from dataclasses import asdict
from hashlib import sha256
from io import StringIO

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.bootstrap import owner, seed
from app.core import db as database
from app.core.config import settings
from app.core.identity import FactorChallenge, OwnerRecovery, PasswordPolicyRow, User
from app.core.passwords import PasswordPolicy
from app.core.security import verify_password
from app.core.settings_store import Setting


@pytest.fixture
def sessions(fresh_database, app_stack):
    engine = create_engine(fresh_database)
    try:
        database.Base.metadata.create_all(engine)
        factory = sessionmaker(engine, autoflush=False, expire_on_commit=False)
        with factory.begin() as db:
            db.add(PasswordPolicyRow(id=1, **asdict(PasswordPolicy())))
        yield factory
    finally:
        engine.dispose()


def test_demo_owner_must_have_separate_password(sessions, monkeypatch):
    common = secrets.token_hex(20)
    monkeypatch.setattr(settings, "demo_seed", True)
    monkeypatch.setattr(settings, "admin_password", common)
    monkeypatch.setattr(settings, "demo_password", common)
    with sessions() as db, pytest.raises(RuntimeError, match="ADMIN_PASSWORD отдельно от DEMO_PASSWORD"):
        seed.seed_if_empty(db)
    with sessions() as db:
        for model in (Setting, User, OwnerRecovery):
            assert db.scalar(select(model)) is None


@pytest.mark.parametrize(("stdin", "stdout"), [(False, True), (True, False)])
def test_owner_rejects_redirected_terminal(monkeypatch, stdin, stdout):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: stdin)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: stdout)
    monkeypatch.setattr(owner, "wire", lambda: pytest.fail("Подключение до проверки терминала"))
    with pytest.raises(SystemExit, match="Требуется интерактивный терминал"):
        owner.main(["activate"])


def _terminal(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(sys, "stdout", output)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(output, "isatty", lambda: True)
    return output


@pytest.mark.parametrize("empty", [True, False])
def test_owner_rejects_empty_or_mismatched_password(monkeypatch, empty):
    terminal = _terminal(monkeypatch)
    answers = iter([secrets.token_hex(32), ""] if empty else [secrets.token_hex(32) for _ in range(3)])
    monkeypatch.setattr(owner, "getpass", lambda prompt: next(answers))
    monkeypatch.setattr(owner, "SessionLocal", lambda: pytest.fail("Нельзя менять пароль без подтверждения"))
    with pytest.raises(SystemExit, match="Пароли не совпали"):
        owner.main(["recover"])
    assert not terminal.getvalue()


def test_owner_console_activation_and_emergency_recovery(sessions, monkeypatch):
    terminal = _terminal(monkeypatch)
    monkeypatch.setattr(settings, "demo_seed", False)
    monkeypatch.setattr(settings, "admin_password", secrets.token_hex(20))
    with sessions() as db:
        assert seed.seed_if_empty(db)

    monkeypatch.setattr(database, "SessionLocal", sessions)
    monkeypatch.setattr(owner, "SessionLocal", sessions)
    monkeypatch.setattr(sys, "argv", [owner.__file__, "activate"])
    runpy.run_path(owner.__file__, run_name="__main__")

    def read_result(prefix):
        line = terminal.readline()
        assert line.startswith(prefix)
        value = line.removeprefix(prefix).strip()
        assert value
        return sha256(value.encode()).hexdigest(), value

    owner.main(["init-recovery"])
    terminal.seek(0)
    activation, _ = read_result("Код подключения ")
    digest, key = read_result("Аварийный ключ ")
    assert not terminal.read()
    with sessions() as db:
        record = db.get_one(OwnerRecovery, 1)
        assert record.digest == digest and not record.activated
        challenge = db.get_one(FactorChallenge, activation)
        assert challenge.user_id == record.user_id and challenge.purpose == "activation_code"

    password = secrets.token_hex(20)
    answers = iter([secrets.token_hex(32), password, password, key, password, password])
    monkeypatch.setattr(owner, "getpass", lambda prompt: next(answers))
    start = terminal.tell()
    with pytest.raises(SystemExit, match="Неверный ключ"):
        owner.main(["recover"])
    assert terminal.tell() == start
    owner.main(["recover"])
    terminal.seek(start)
    replacement, _ = read_result("Аварийный ключ ")
    renewed, _ = read_result("Код подключения ")
    assert not terminal.read()
    assert replacement != digest
    with sessions() as db:
        record = db.get_one(OwnerRecovery, 1)
        assert record.digest == replacement and record.activated
        assert verify_password(password, db.get_one(User, record.user_id).password_hash)
        assert db.get(FactorChallenge, activation) is None
        assert db.get_one(FactorChallenge, renewed).user_id == record.user_id
