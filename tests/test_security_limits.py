import unittest
from datetime import UTC, datetime, timedelta


class LimitTest(unittest.TestCase):
    def test_at_boundary(self):
        from app.modules.access.domain.limits import active

        now = datetime.now(UTC)
        self.assertFalse(active(now, now, None, now))
        self.assertFalse(active(now + timedelta(seconds=1), now - timedelta(minutes=5), 5, now))
        self.assertTrue(active(now + timedelta(seconds=1), now - timedelta(minutes=5), None, now))

    def test_required_limits(self):
        from pydantic import ValidationError

        from app.modules.access.interface.recovery_schemas import Limits

        data = dict(hours=48, idle_minutes=None, devices=None, pair_attempts=10, ip_attempts=50, code_attempts=5)
        Limits.model_validate(data)
        for key in data:
            for bad in (0, -1, True, "1"):
                with self.assertRaises(ValidationError):
                    Limits.model_validate(data | {key: bad})


def test_concurrent_form_and_api_share_last_ip_attempt(db) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from uuid import uuid4

    from sqlalchemy import func, select

    from app.core.db import SessionLocal
    from app.core.errors import TooManyRequests, Unauthorized
    from app.core.identity import LoginAttempt
    from app.core.sessions import limits
    from app.modules.access.application import auth

    ip = f"2001:db8::{uuid4().hex[:4]}"
    limit = limits(db).ip_attempts
    db.add_all(LoginAttempt(key=f"ip:{ip}|user:prior") for _ in range(limit - 1))
    db.commit()
    start = Barrier(2, timeout=10)

    def attempt(via_form: bool) -> int:
        with SessionLocal() as session:
            start.wait()
            try:
                auth.login(session, ip, f"unknown-{via_form}", "invalid-password", via_form=via_form)
            except (Unauthorized, TooManyRequests) as exc:
                return exc.status_code
            raise AssertionError("Unexpected login")

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, [True, False])) == [401, 429]
    assert db.scalar(select(func.count()).select_from(LoginAttempt).where(LoginAttempt.key.like(f"ip:{ip}|%"))) == limit
