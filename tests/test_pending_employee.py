import unittest

from pydantic import ValidationError

from app.modules.employees.application.directory import EmployeeIn


class PendingEmployeeTest(unittest.TestCase):
    def test_reject_legacy_password_even_when_empty(self):
        EmployeeIn(full_name="Иван")
        for value in (None, "", "legacy"):
            with self.subTest(value=value), self.assertRaisesRegex(ValidationError, "приглашение"):
                EmployeeIn.model_validate({"full_name": "Иван", "password": value})
