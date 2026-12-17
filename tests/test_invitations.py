import unittest
from datetime import UTC, datetime, timedelta


class InvitationTest(unittest.TestCase):
    def test_no_password_overwrite(self):
        from app.core.errors import Conflict
        from app.modules.access.domain.grants import installation_required

        self.assertTrue(installation_required(False, "new"))
        self.assertFalse(installation_required(True, None))
        for exists, password in [(False, None), (False, ""), (True, "new"), (True, "")]:
            with self.assertRaises(Conflict):
                installation_required(exists, password)

    def test_expiry(self):
        from app.modules.access.domain.grants import invitation_until

        now = datetime.now(UTC)
        self.assertEqual(invitation_until(now), now + timedelta(hours=24))
