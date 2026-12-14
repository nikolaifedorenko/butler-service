"""Ветви заявлений (docs/application/statements.py): пустое название вида при правке,
код вне формата в загрузке/удалении бланка, _hours_between (прямой интервал, через
полночь, мусор вместо времени), битые и инвертированные даты рендера, авто-подсчёт
часов из «с/до», когда часы не переданы."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Validation
from app.core.identity import User
from app.modules.docs.adapters.orm import StatementKind
from app.modules.docs.adapters.statements import SqlStatementStore
from app.modules.docs.adapters.templates import DocumentFiles
from app.modules.docs.application import statements
from app.modules.docs.application.statements import KindUpdate, RenderIn
from app.modules.docs.ports.statements import StatementResources
from app.modules.people.application import Employee


def _resources(db) -> StatementResources:
    return StatementResources(SqlStatementStore(db), DocumentFiles())


def _principal(db, username: str = "admin") -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    return Principal(user, db.get(Employee, user.employee_id) if user.employee_id else None)


def _ivanov_id(db) -> int:
    user = db.scalar(select(User).where(User.username == "ivanov"))
    return db.get(Employee, user.employee_id).id


# ── виды заявлений ───────────────────────────────────────────────────────────

def test_update_kind_rejects_blank_name(db):
    kind = db.scalar(select(StatementKind))
    assert kind is not None
    with pytest.raises(Validation, match="пустым"):
        statements.update_kind(_resources(db), _principal(db), kind.id, KindUpdate(name="   "))


# ── фирменные бланки ─────────────────────────────────────────────────────────

def test_upload_template_rejects_bad_code(db):
    with pytest.raises(Validation, match="Неизвестный вид"):
        statements.upload_template(_resources(db), _principal(db), "BAD CODE", b"data", None)


def test_remove_template_rejects_bad_code(db):
    with pytest.raises(Validation, match="Неизвестный вид"):
        statements.remove_template(_resources(db), _principal(db), "BAD CODE")


# ── часы интервала ───────────────────────────────────────────────────────────

def test_hours_between_variants():
    assert statements._hours_between("14:00", "16:00") == 2.0
    assert statements._hours_between("22:00", "06:00") == 8.0      # интервал через полночь
    assert statements._hours_between("abc", "16:00") == 0.0        # не время — без падения


# ── формирование заявления ───────────────────────────────────────────────────

def test_render_rejects_bad_dates(db):
    data = RenderIn(type="vacation_paid", employee_id=_ivanov_id(db),
                    date_from="15.01.2029", date_to="2029-01-20")
    with pytest.raises(Validation, match="ГГГГ-ММ-ДД"):
        statements.render(_resources(db), _principal(db), data)


def test_render_rejects_inverted_period(db):
    data = RenderIn(type="vacation_paid", employee_id=_ivanov_id(db),
                    date_from="2029-01-20", date_to="2029-01-15")
    with pytest.raises(Validation, match="раньше"):
        statements.render(_resources(db), _principal(db), data)


def test_render_counts_hours_from_interval(db, monkeypatch):
    """Часы не переданы — считаем из «с/до» и кладём готовый перечень в плейсхолдеры."""
    captured: dict = {}
    resources = _resources(db)
    real = resources.files.fill

    def spy(code, values, fallback):
        captured.update(values)
        return real(code, values, fallback)

    monkeypatch.setattr(resources.files, "fill", spy)
    data = RenderIn(type="vacation_paid", employee_id=_ivanov_id(db),
                    date_from="2029-01-15", date_to="2029-01-16",
                    from_time="14:00", until_time="16:00")
    content, name, _ = statements.render(resources, _principal(db), data)
    assert name.endswith(".docx") and content
    assert str(captured["hours"]) == "2"
    assert captured["intervals"].startswith("с 14:00 до 16:00")


def test_employee_details_survive_detach(db):
    """Данные для бланка остаются доступны без ленивой загрузки подразделения."""
    from app.modules.people.application.catalog import Department

    employee = Employee(full_name="Проверка снимка", subdivision="Ресепшен")
    db.add(employee)
    db.flush()
    store = SqlStatementStore(db)
    without = store.employee(employee.id)
    employee.department = Department(name="Отдел для проверки снимка")
    db.flush()
    assigned = store.employee(employee.id)
    db.expunge_all()
    assert without is not None and without.department_name == ""
    assert assigned is not None and assigned.department_name == "Отдел для проверки снимка"
    assert assigned.subdivision == "Ресепшен"
