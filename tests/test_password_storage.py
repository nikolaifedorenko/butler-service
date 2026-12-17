import secrets
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.errors import Validation
from app.core.identity import User
from app.core.passwords import PasswordPolicy
from app.core.security import verify_password
from app.modules.access.application import passwords


def test_history_and_age(db):
    store = passwords.store(db)
    assert store.policy() == PasswordPolicy()
    store.save(PasswordPolicy(history_count=1, max_age_days=1))
    user_id = db.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    previous = secrets.token_hex()
    passwords.install(db, user_id, previous, now)
    passwords.install(db, user_id, secrets.token_hex(), now)
    assert not passwords.expired(db, user_id, now)
    assert passwords.expired(db, user_id, now + timedelta(days=1))
    with pytest.raises(Validation):
        passwords.install(db, user_id, previous, now)
    history = store.history(user_id, 2)
    assert len(history) == 1 and verify_password(previous, history[0])


def test_install_rollback(db):
    store = passwords.store(db)
    uid = db.scalar(select(User.id).limit(1))
    before = store.current(uid, lock=False)
    store.save(PasswordPolicy(history_count=1))
    passwords.install(db, uid, secrets.token_hex(), datetime.now(UTC))
    db.rollback()
    assert store.current(uid, lock=False) == before
    assert not store.history(uid, 2)


def test_history_disabled(db):
    uid = db.scalar(select(User.id).limit(1))
    passwords.install(db, uid, secrets.token_hex(), datetime.now(UTC))
    assert not passwords.store(db).history(uid, 2)
