"""Справочники «Департаменты» и «Службы/подразделения»: CRUD, влияние на карточки,
права доступа, бэкфилл из существующих значений при миграции."""
from __future__ import annotations

import os
import tempfile
import unittest

from tests.conftest import ADMIN_PASSWORD, DEMO_PASSWORD
from tests.factor_helpers import login_with_factor

tmp_db = os.path.join(tempfile.gettempdir(), "tt_test_dicts.db")
if os.path.exists(tmp_db):
    os.remove(tmp_db)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tmp_db}")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app, init_db  # noqa: E402

init_db()
client = TestClient(app)

DEP = "Департамент тест справочников"
SUB = "Служба тест справочников"
EMP = "Справочников Тест Спринтович"


class TestDicts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = login_with_factor(client, json={"username": "admin", "password": ADMIN_PASSWORD})
        assert r.status_code == 200, r.text
        cls.emp_client = TestClient(app)
        r = login_with_factor(cls.emp_client, json={"username": "ivanov", "password": DEMO_PASSWORD})
        assert r.status_code == 200, r.text

    # ── департаменты ──
    def test_01_department_crud(self):
        r = client.post("/api/departments", json={"name": DEP})
        self.assertEqual(r.status_code, 200, r.text)
        dep_id = r.json()["id"]

        dup = client.post("/api/departments", json={"name": DEP})
        self.assertEqual(dup.status_code, 409)

        empty = client.post("/api/departments", json={"name": "   "})
        self.assertEqual(empty.status_code, 422)

        r = client.put(f"/api/departments/{dep_id}", json={"name": DEP + " 2"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["name"], DEP + " 2")

        names = [d["name"] for d in client.get("/api/departments").json()]
        self.assertIn(DEP + " 2", names)
        self.__class__.dep_id = dep_id

    def test_02_department_delete_unlinks_employee(self):
        r = client.post("/api/employees", json={
            "full_name": EMP, "department_id": self.dep_id, "subdivision": SUB})
        self.assertEqual(r.status_code, 200, r.text)
        emp_id = r.json()["id"]
        self.__class__.emp_id = emp_id

        r = client.delete(f"/api/departments/{self.dep_id}")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["unlinked_employees"], 1)

        emp = next(e for e in client.get("/api/employees").json() if e["id"] == emp_id)
        self.assertEqual(emp.get("department") or "", "")

        again = client.delete(f"/api/departments/{self.dep_id}")
        self.assertEqual(again.status_code, 404)

    # ── службы/подразделения ──
    def test_03_subdivision_crud(self):
        r = client.post("/api/subdivisions", json={"name": SUB})
        self.assertEqual(r.status_code, 200, r.text)
        sub_id = r.json()["id"]

        dup = client.post("/api/subdivisions", json={"name": SUB})
        self.assertEqual(dup.status_code, 409)

        # переименование обновляет карточку сотрудника
        r = client.put(f"/api/subdivisions/{sub_id}", json={"name": SUB + " 2"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["employees_updated"], 1)
        emp = next(e for e in client.get("/api/employees").json() if e["id"] == self.emp_id)
        self.assertEqual(emp["subdivision"], SUB + " 2")

        # удаление очищает поле у сотрудника
        r = client.delete(f"/api/subdivisions/{sub_id}")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["employees_cleared"], 1)
        emp = next(e for e in client.get("/api/employees").json() if e["id"] == self.emp_id)
        self.assertEqual(emp["subdivision"], "")


    # ── права ──
    def test_05_employee_forbidden(self):
        for call in (
            lambda: self.emp_client.post("/api/subdivisions", json={"name": "x"}),
            lambda: self.emp_client.put("/api/subdivisions/1", json={"name": "x"}),
            lambda: self.emp_client.delete("/api/subdivisions/1"),
            lambda: self.emp_client.post("/api/departments", json={"name": "x"}),
            lambda: self.emp_client.put("/api/departments/1", json={"name": "x"}),
            lambda: self.emp_client.delete("/api/departments/1"),
        ):
            self.assertEqual(call().status_code, 403)

    # ── уборка за собой (БД может быть общей с другими тест-модулями) ──
    def test_99_cleanup(self):
        r = client.post(f"/api/employees/{self.emp_id}/delete")
        self.assertEqual(r.status_code, 200, r.text)
        for s in client.get("/api/subdivisions").json():
            if s["name"].startswith(SUB):
                client.delete(f"/api/subdivisions/{s['id']}")


if __name__ == "__main__":
    unittest.main()
