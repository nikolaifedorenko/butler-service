"""Проверки правил доступа без подключения к базе."""
from types import SimpleNamespace

import pytest

from app.core.errors import Forbidden, Validation
from app.core.principal import Principal


def test_rank_uses_current_session():
    from app.core import role_policy

    actor = Principal(SimpleNamespace(role="admin"), None)
    roles = {"admin": SimpleNamespace(title="А", rank=100, max_assignable_rank=100),
             "employee": SimpleNamespace(title="С", rank=1, max_assignable_rank=-1)}
    role_policy.check_account(actor, roles, "admin", "admin")
    role_policy.check_role(actor, roles, roles["admin"])
    actor.impersonated = True
    with pytest.raises(Forbidden, match="Недостаточно прав"):
        role_policy.check_account(actor, roles, "employee")
    with pytest.raises(Forbidden, match="Права роли"):
        role_policy.check_role(actor, roles, roles["employee"])
    with pytest.raises(Validation, match="Неизвестная роль"):
        role_policy.check_account(actor, roles, None, "unknown")


def test_grant_replacement_and_membership():
    from app.modules.access.domain import rights

    before = {"a": "deny", "b": "allow", "c": "deny"}
    after = {"a": "default", "b": "allow", "c": "deny", "d": "allow"}
    assert rights.widened(before, after, set()) == {"a", "d"}
    assert rights.widened(before, after, {"a", "d"}) == set()
    assert rights.membership_widened(before.items(), set(), {1}, set()) == {"b"}
    assert rights.membership_widened(before.items(), {"a"}, set(), {1}) == {"c"}


@pytest.mark.parametrize(("rank", "limit"), [(0, -1), (100, 1), (1, -2), (1, 2)])
def test_invalid_custom_role(rank, limit):
    from app.modules.access.domain import rights

    with pytest.raises(Validation):
        rights.role_title("Роль", rank, limit)


def test_rank_denials_and_unknown_roles():
    from app.core import role_policy

    actor = Principal(SimpleNamespace(role="supervisor"), None)
    roles = {"supervisor": SimpleNamespace(title="С", rank=5, max_assignable_rank=1)}
    role_policy.check_account(actor, roles, None)
    role_policy.check_account(actor, roles, "unknown")
    with pytest.raises(Forbidden, match="Изменять"):
        role_policy.check_account(actor, roles, "supervisor")
    with pytest.raises(Forbidden, match="Назначать"):
        role_policy.check_account(actor, roles, None, "supervisor")
    with pytest.raises(Forbidden, match="Недостаточно"):
        role_policy.check_account(actor, {}, None)


def test_role_and_grant_validation():
    from app.modules.access.domain import rights

    assert rights.role_title(" Роль ", 1, -1) == "Роль"
    with pytest.raises(Validation, match="название"):
        rights.role_title(" ", 1, 1)
    assert rights.clean_grants({"a": "default", "b": "deny"}, {"a", "b"}) == {"b": "deny"}
    with pytest.raises(Validation, match="a, b"):
        rights.clean_grants({"a": "allow", "b": "other"}, {"b"})


def test_unknown_login_verifies_dummy_and_commits_failure(monkeypatch):
    from contextlib import nullcontext

    from app.core.errors import Unauthorized
    from app.core.passwords import PasswordWriter
    from app.modules.access.application import auth
    from app.modules.access.ports.auth import AuthServices

    events = []
    store = SimpleNamespace(
        transaction=nullcontext, lock_login_attempts=lambda _: None,
        attempt_limits=lambda: (10, 50), attempts=lambda *_: 0, ip_attempts=lambda *_: 0,
        candidate=lambda _: None, record_failure=lambda _, key: events.append(key),
        commit=lambda: events.append("commit"),
    )

    def verify(password, stored):
        events.append(("verify", stored))
        return True

    services = AuthServices(PasswordWriter(str, str, str, str, str), verify, lambda _: False, "dummy", lambda: False)
    monkeypatch.setattr(auth, "_factory", lambda db: db, raising=False)
    monkeypatch.setattr(auth, "_services", services, raising=False)
    with pytest.raises(Unauthorized, match="Неверный логин или пароль"):
        auth.login(store, "local", " Unknown ", "")
    assert events == [("verify", "dummy"), "ip:local|user:unknown", "commit"]
    with pytest.raises(Forbidden, match="отключён"):
        auth.impersonate(store, Principal(SimpleNamespace(role="admin"), None), 1)
