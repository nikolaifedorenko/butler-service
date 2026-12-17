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

    def test_bad_code_does_not_commit_callers_changes(self):
        from unittest.mock import patch

        from app.core.errors import Conflict
        from app.core.identity import SecurityGrant
        from app.modules.access.adapters.factors import SqlFactorStore
        from app.modules.access.adapters.grants import SqlGrants

        class OuterTransaction:
            def commit(self):
                raise AssertionError("Сценарий зафиксировал транзакцию вызывающего кода")

        grant = SecurityGrant(user_id=5, code_hash=None)
        now = datetime.now(UTC)
        with (
            patch.object(SqlFactorStore, "limited", return_value=False),
            patch.object(SqlFactorStore, "failure"),
            self.assertRaises(Conflict),
        ):
            SqlGrants(OuterTransaction()).check_code(grant, "12345678", now)
