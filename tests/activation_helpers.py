"""Подготовка пароля нового сотрудника через очную выдачу."""

from fastapi.testclient import TestClient

from tests.conftest import DEMO_PASSWORD


def activate_employee(admin, employee_id):
    from app.main import app

    result = admin.post(
        "/api/auth/invitations", json={"employee_id": employee_id, "personal": True, "identity_checked": True}
    )
    assert result.status_code == 200
    grant = result.json()
    activated = TestClient(app).post(
        "/api/auth/invitations/activate",
        json={"token": grant["token"], "code": grant["code"], "password": DEMO_PASSWORD},
    )
    assert activated.status_code == 200
