import unittest
from datetime import UTC, datetime, timedelta


class ContactTest(unittest.TestCase):
    def test_only_https_origin(self):
        from app.modules.access.adapters.delivery import link

        for origin in ("", "http://test", "https://test#fragment", "https://user@test"):
            with self.assertRaises(ValueError):
                link(origin, "email", "test")
        self.assertEqual(link("https://example.org/", "email", "test"), "https://example.org/#email=test")

    def test_version_and_expiry(self):
        from app.modules.access.domain.grants import valid

        now = datetime.now(UTC)
        self.assertFalse(valid(1, 2, now + timedelta(seconds=1), now))
        self.assertFalse(valid(1, 1, now, now))
        self.assertTrue(valid(1, 1, now + timedelta(seconds=1), now))
