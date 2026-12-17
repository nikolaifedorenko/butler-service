"""Быстрые правки безопасности:

1. logout отзывает сессию на сервере (удаление записи user_sessions), а не только удаляет cookie;
2. цвета (должность, тип смены) — только #rgb/#rrggbb: они попадают в style=…;
3. стартовая миграция v7.1 больше не очищает расчётные таблицы;
4. /api/selfcheck без входа не раскрывает схему БД (покрыто в test_selfcheck.py).
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tests.activation_helpers import activate_employee
from tests.conftest import DEMO_PASSWORD, login_password
from tests.factor_helpers import login_with_factor


def _login(app, username: str) -> TestClient:
    c = TestClient(app)
    r = login_with_factor(c, json={"username": username, "password": login_password(username)})
    assert r.status_code == 200, r.text
    return c


# ── 1. logout ────────────────────────────────────────────────────────────────

def test_logout_otzyvaet_skopirovannuyu_cookie(app_stack, admin_client):
    """Отдельный пользователь: logout отзывает ВСЕ сессии пользователя, и общий
    демо-логин сломал бы сессии других тестов."""
    from app.core.config import settings

    r = admin_client.post("/api/employees", json={
        "full_name": "Выходов Тест Тестович", "username": "logout.test",
        "role": "employee"})
    assert r.status_code == 200, r.text
    activate_employee(admin_client,r.json()["id"])
    c = _login(app_stack["app"], "logout.test")
    stolen = c.cookies.get(settings.cookie_name)
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200

    attacker = TestClient(app_stack["app"])
    attacker.cookies.set(settings.cookie_name, stolen)
    assert attacker.get("/api/auth/me").status_code == 401, \
        "после выхода скопированная cookie не должна работать"
    # повторный вход выдаёт новую рабочую сессию
    assert _login(app_stack["app"], "logout.test").get("/api/auth/me").status_code == 200


def test_srok_sessii_po_umolchaniyu_ne_bolee_48_chasov():
    from app.core.config import Settings

    assert Settings.model_fields["session_ttl_hours"].default <= 48


def test_auth_me_includes_hotel_time_for_any_authenticated_role(admin_client, employee_client):
    from app.core.time import local_now

    for client in (admin_client, employee_client):
        before = local_now().replace(tzinfo=None, microsecond=0)
        response = client.get("/api/auth/me")
        assert response.status_code == 200, response.text
        payload = response.json()
        local_timestamp = dt.datetime.fromisoformat(payload["server_time_local"])
        assert before <= local_timestamp <= local_now().replace(tzinfo=None)
        if payload["today"]:
            assert local_timestamp.date().isoformat() == payload["today"]["date"]


# ── 2. цвета ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ['red"><a href=//evil>x</a>', "url(//evil/x.png)",
                                 "#12345", "#gggggg", "javascript:alert(1)"])
def test_cvet_dolzhnosti_tolko_hex(admin_client, bad):
    r = admin_client.post("/api/employees", json={"full_name": "Цветов Тест Тестович",
                                                  "group_color": bad})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("bad", ['#fff" onmouseover="x', "blue;background:url(//e)"])
def test_cvet_tipa_smeny_tolko_hex(admin_client, bad):
    r = admin_client.post("/api/shift-types", json={"code": "ZZ_BAD", "name": "x", "color": bad})
    assert r.status_code == 422, r.text


def test_normalize_hex_color():
    from app.core.format import normalize_hex_color

    assert normalize_hex_color("#ABCDEF", "#000") == "#abcdef"
    assert normalize_hex_color("#abc", "#000") == "#abc"
    assert normalize_hex_color("", "#8a94a6") == "#8a94a6"
    assert normalize_hex_color(None, "#8a94a6") == "#8a94a6"
    with pytest.raises(ValueError):
        normalize_hex_color("red", "#000")
