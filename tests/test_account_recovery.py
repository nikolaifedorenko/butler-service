import unittest


class RecoveryTest(unittest.TestCase):
    def test_double_loss_requires_two_authorizations(self):
        from pydantic import ValidationError

        from app.modules.access.interface.recovery_schemas import RecoveryApproval

        data = dict(employee_id=3, personal=True, identity_checked=True, code="123456", purpose="both")
        for fields in (
            {"decision": "finish"},
            {"second_code": "123456", "second_identity_checked": True},
            {"identity_checked": False},
        ):
            with self.assertRaises(ValidationError):
                RecoveryApproval.model_validate(data | fields)
        RecoveryApproval.model_validate(data | {"decision": "finish", "second_identity_checked": True})
