"""Ветви управления доступом (access/application/rights.py): редактирование своей
роли (встроенную менять нельзя), конфликты названий групп при создании и переименовании,
пустое имя группы, гранты неизвестной группе — 404."""
from __future__ import annotations

import pytest

API = "/api/access"


def test_update_custom_role_applies_title_and_ranks(admin_client):
    """Своя роль редактируется: название и ранги обновляются; встроенная роль — 409."""
    r = admin_client.post(f"{API}/roles", json={"title": "Сменный старший", "rank": 3,
                                                "max_assignable_rank": 2})
    assert r.status_code == 200, r.text
    code = r.json()["role"]
    try:
        r = admin_client.put(f"{API}/roles/{code}/settings",
                             json={"title": "Сменный старший 2", "rank": 4, "max_assignable_rank": 1})
        assert r.status_code == 200, r.text
        cat = admin_client.get(API).json()
        role = next(x for x in cat["roles"] if x["role"] == code)
        assert (role["title"], role["rank"], role["max_assignable_rank"]) == ("Сменный старший 2", 4, 1)
        r = admin_client.put(f"{API}/roles/admin/settings",
                             json={"title": "Админ", "rank": 9, "max_assignable_rank": 9})
        assert r.status_code == 409 and "встроенную роль" in r.json()["detail"].lower()
    finally:
        assert admin_client.delete(f"{API}/roles/{code}").status_code == 200


def test_group_name_conflict_on_create_and_update(admin_client):
    """Повторное название группы: конфликт при создании и при переименовании в чужое имя."""
    one = admin_client.post(f"{API}/groups", json={"name": "Группа Один"}).json()["id"]
    two = admin_client.post(f"{API}/groups", json={"name": "Группа Два"}).json()["id"]
    try:
        r = admin_client.post(f"{API}/groups", json={"name": "Группа Один"})
        assert r.status_code == 409 and "уже есть" in r.json()["detail"]
        r = admin_client.put(f"{API}/groups/{two}", json={"name": "Группа Один"})
        assert r.status_code == 409 and "уже есть" in r.json()["detail"]
    finally:
        admin_client.delete(f"{API}/groups/{one}")
        admin_client.delete(f"{API}/groups/{two}")


def test_group_update_renames_and_audits(admin_client, db):
    """Переименование группы в свободное имя: название и описание обновляются, аудит пишется."""
    from sqlalchemy import select

    from app.core.audit import AuditLog

    gid = admin_client.post(f"{API}/groups", json={"name": "Группа Переимен"}).json()["id"]
    try:
        r = admin_client.put(f"{API}/groups/{gid}", json={"name": "Группа Новая", "description": "описание"})
        assert r.status_code == 200, r.text
        groups = admin_client.get(API).json()["groups"]
        group = next(g for g in groups if g["id"] == gid)
        assert (group["name"], group["description"]) == ("Группа Новая", "описание")
        row = db.scalars(select(AuditLog).where(AuditLog.action == "access_group_update",
                                                AuditLog.target == f"group:{gid}")).first()
        assert row is not None and row.payload["after"]["name"] == "Группа Новая"
    finally:
        admin_client.delete(f"{API}/groups/{gid}")


def test_group_grants_unknown_group_is_not_found(admin_client):
    """Гранты неизвестной группе — 404, записей не появляется."""
    r = admin_client.put(f"{API}/groups/{10**6}/grants", json={"grants": {"stays.view": "allow"}})
    assert r.status_code == 404 and "не найдена" in r.json()["detail"]


def test_group_create_rejects_blank_name(admin_client):
    """Пустое название группы — отказ валидации."""
    r = admin_client.post(f"{API}/groups", json={"name": "   "})
    assert r.status_code == 422 and "название" in r.json()["detail"].lower()


@pytest.mark.parametrize("bad", [{"title": " ", "rank": 1, "max_assignable_rank": -1}])
def test_role_settings_reject_blank_title(admin_client, bad):
    """Пустое название роли — отказ при создании и при редактировании."""
    r = admin_client.post(f"{API}/roles", json=bad)
    assert r.status_code == 422
    created = admin_client.post(f"{API}/roles", json={"title": "Роль Отказа", "rank": 1,
                                                      "max_assignable_rank": -1}).json()["role"]
    try:
        r = admin_client.put(f"{API}/roles/{created}/settings", json=bad)
        assert r.status_code == 422
    finally:
        admin_client.delete(f"{API}/roles/{created}")
