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
