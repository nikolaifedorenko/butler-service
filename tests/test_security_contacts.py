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

    def test_no_unverified_contact_shown_for_approval(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.core.errors import Conflict
        from app.modules.access.application import contacts

        row = SimpleNamespace(verified_at=None, value="employee@example.org", version=2)
        repo = SimpleNamespace(
            contact=lambda uid, channel: row, target=lambda actor, employee_id: SimpleNamespace(id=8)
        )
        with patch.object(contacts, "store", return_value=repo):
            with self.assertRaises(Conflict):
                contacts.review(None, None, 1, "email")
            row.verified_at = datetime.now(UTC)
            self.assertEqual(contacts.review(None, None, 1, "email"), {"value": "employee@example.org", "version": 2})
