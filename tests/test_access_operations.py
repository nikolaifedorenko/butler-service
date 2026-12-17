"""Вход и права — операции прикладного слоя (ADR-0013, раздел 4)."""
from __future__ import annotations

import pytest
from sqlalchemy import delete, func, select

from app.core import errors
from app.core.audit import AuditLog
from app.core.identity import AccessGroup, LoginAttempt, User
from app.core.time import now as factor_now
from app.modules.access.application import auth, rights
from tests.conftest import DEMO_PASSWORD

IP = "203.0.113.77"


@pytest.fixture()
def admin(db):
    from app.core.auth import Principal

    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


@pytest.fixture()
def attempts(db):
    yield
    db.rollback()
    db.execute(delete(LoginAttempt).where(LoginAttempt.key.like(f"ip:{IP}|%")))
    db.commit()


def _failures(app_stack, username: str) -> int:
    with app_stack["SessionLocal"]() as other:        # другая сессия видит только зафиксированное
        return other.scalar(select(func.count()).select_from(LoginAttempt)
                            .where(LoginAttempt.key == auth.attempt_key(IP, username)))


def test_failed_login_is_recorded_although_operation_is_rolled_back(app_stack, db, attempts):
    """Отказ входа откатывает операцию, но неудачная попытка остаётся — иначе лимит не работал бы."""
    with pytest.raises(errors.Unauthorized, match="Неверный логин или пароль") as exc:
        auth.login(db, IP, "admin", "не тот пароль")
    assert exc.value.status_code == 401
    assert _failures(app_stack, "admin") == 1
    with pytest.raises(errors.Unauthorized):
        auth.login(db, IP, "нет-такого-логина", "x")
    assert _failures(app_stack, "нет-такого-логина") == 1


def test_login_limit_and_reset_on_success(app_stack, db, attempts):
    for _ in range(auth.LOGIN_MAX_ATTEMPTS):
        with pytest.raises(errors.Unauthorized):
            auth.login(db, IP, "ivanov", "не тот")
    with pytest.raises(errors.TooManyRequests) as exc:
        auth.login(db, IP, "ivanov", DEMO_PASSWORD)           # верный пароль уже не помогает
    assert exc.value.status_code == 429
    from tests.factor_helpers import prepare
    prepare("smirnov")
    step, token = auth.login(db, IP, "smirnov", DEMO_PASSWORD)     # другой логин с того же адреса входит
    assert step == "verify" and token
    assert _failures(app_stack, "ivanov") == auth.LOGIN_MAX_ATTEMPTS


def test_successful_login_is_audited_and_opens_session(db, attempts, monkeypatch):
    before = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "login"))
    from app.modules.access.application.factors import verify
    from tests.factor_helpers import next_code
    code = next_code("smirnov", monkeypatch)
    _, challenge = auth.login(db, IP, " Smirnov ", DEMO_PASSWORD, via_form=True)
    principal, token = verify(db, challenge, code)
    from app.core.sessions import find_session

    row = find_session(db, token)
    assert row is not None and row.user_id == principal.user.id and not row.impersonated
    db.rollback()
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "login")) == before + 1
    last = db.scalar(select(AuditLog).where(AuditLog.action == "login").order_by(AuditLog.id.desc()))
    assert last.target == "user:smirnov"


def test_change_password_refusals_do_not_touch_sessions(db):
    from app.core.auth import Principal

    user = db.scalar(select(User).where(User.username == "smirnov"))
    from app.core.sessions import find_session, open_session

    token = open_session(db, user, None, verified_at=factor_now())
    db.commit()
    row = find_session(db, token)
    principal = Principal(user, None, session_id=row.id, factor_verified_at=row.factor_verified_at)
    for old, new, text in (("не тот", "NewPass-2026", "Неверный текущий пароль"),
                           (DEMO_PASSWORD, "123", "слишком короткий")):
        with pytest.raises(errors.Rejected, match=text):
            auth.change_password(db, principal, old, new)
    db.expire_all()

    assert find_session(db, token) is not None, "отказ смены пароля не должен завершать сессии"


def test_stop_impersonation_requires_impersonation(db, admin):
    with pytest.raises(errors.Rejected, match="не в режиме просмотра"):
        auth.stop_impersonation(db, admin)
    with pytest.raises(errors.NotFound, match="Сотрудник не найден"):
        auth.impersonate(db, admin, 10**9)


@pytest.mark.parametrize("call, error, text", [
    (lambda db, p: rights.create_role(db, p, rights.RoleIn(title=" ", rank=30, max_assignable_rank=10)),
     errors.Validation, "Укажите название роли"),
    (lambda db, p: rights.create_role(db, p, rights.RoleIn(title="x", rank=100, max_assignable_rank=10)),
     errors.Validation, "от 1 до 99"),
    (lambda db, p: rights.update_role(db, p, "manager", rights.RoleIn(title="x", rank=30, max_assignable_rank=10)),
     errors.Conflict, "Встроенную роль"),
    (lambda db, p: rights.delete_role(db, p, "нет"), errors.NotFound, "Неизвестная роль"),
    (lambda db, p: rights.create_group(db, p, rights.GroupIn(name="")), errors.Validation, "название группы"),
    (lambda db, p: rights.put_members(db, p, 10**9, rights.MembersIn(user_ids=[])), errors.NotFound, "Группа не найдена"),
    (lambda db, p: rights.put_user_grants(db, p, p.user.id, rights.GrantsIn(grants={"access.manage": "deny"})),
     errors.Conflict, "Нельзя снять с себя"),
    (lambda db, p: rights.put_user_grants(db, p, p.user.id, rights.GrantsIn(grants={"cars.view": "может быть"})),
     errors.Validation, "Неизвестные права или значения"),
])
def test_rights_refusal_is_typed_error(db, admin, call, error, text):
    with pytest.raises(error, match=text):
        call(db, admin)


def test_group_with_bad_members_is_not_changed(app_stack, db, admin):
    """Состав группы заменяется целиком или не меняется: несуществующий пользователь — отказ."""
    name = "Проверка состава группы"
    gid = rights.create_group(db, admin, rights.GroupIn(name=name))
    try:
        ivanov = db.scalar(select(User.id).where(User.username == "ivanov"))
        rights.put_members(db, admin, gid, rights.MembersIn(user_ids=[ivanov]))
        with pytest.raises(errors.Validation, match="Пользователи не найдены"):
            rights.put_members(db, admin, gid, rights.MembersIn(user_ids=[10**9]))
        group = next(g for g in rights.catalog(db)["groups"] if g["id"] == gid)
        assert group["members"] == [ivanov]
    finally:
        rights.delete_group(db, admin, gid)
    with app_stack["SessionLocal"]() as other:
        assert other.scalar(select(func.count()).select_from(AccessGroup).where(AccessGroup.name == name)) == 0


def test_group_and_audit_rollback_together(app_stack, db, admin, monkeypatch):
    """После flush группы сбой журнала не должен оставить группу в базе."""
    from uuid import uuid4

    from app.modules.access.adapters.rights import SqlRightsStore

    name = f"rollback-{uuid4()}"

    def reject_audit(self, principal, action, target, payload):
        assert action == "access_group_create"
        assert self.db.scalar(select(AccessGroup.id).where(AccessGroup.name == name)) is not None
        raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(SqlRightsStore, "audit", reject_audit)
    with pytest.raises(RuntimeError, match="журнал недоступен"):
        rights.create_group(db, admin, rights.GroupIn(name=name))
    with app_stack["SessionLocal"]() as other:
        assert other.scalar(select(AccessGroup.id).where(AccessGroup.name == name)) is None


def test_logout_rollback_keeps_session(app_stack, db, admin, monkeypatch):
    """Если журнал недоступен, отзыв сеансов откатывается вместе с выходом."""
    from app.core.sessions import find_session, open_session, revoke_session
    from app.modules.access.adapters.auth import SqlAuthStore

    token = open_session(db, admin.user, None, verified_at=factor_now())
    db.commit()

    def reject_audit(self, principal, action, target, payload=None):
        assert action == "logout"
        assert find_session(self.db, token) is None
        raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(SqlAuthStore, "audit", reject_audit)
    try:
        with pytest.raises(RuntimeError, match="журнал недоступен"):
            auth.logout(db, admin)
        with app_stack["SessionLocal"]() as other:
            assert find_session(other, token) is not None
    finally:
        row = find_session(db, token)
        if row:
            revoke_session(db, row.id)
            db.commit()


def test_change_password_forbidden_in_employee_mode(db, admin):
    admin.impersonated = True
    with pytest.raises(errors.Forbidden):
        auth.change_password(db, admin, DEMO_PASSWORD, DEMO_PASSWORD)


def test_login_locks_credentials_until_transaction_ends(db, app_stack):
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from app.modules.access.adapters.auth import SqlAuthStore

    candidate = SqlAuthStore(db).candidate("admin")
    with app_stack["SessionLocal"]() as other:
        other.execute(text("SET LOCAL lock_timeout = '200ms'"))
        with pytest.raises(OperationalError) as exc:
            other.execute(select(User).filter_by(id=candidate.user.id).with_for_update())
        assert exc.value.orig.pgcode == "55P03"
        other.rollback()
        db.rollback()
        assert other.scalar(select(User).filter_by(username="admin").with_for_update(nowait=True))


def test_login_reloads_credentials_after_password_change(db, app_stack, attempts):
    import secrets

    from argon2 import PasswordHasher

    from app.core.identity import UserSession
    from app.core.security import hash_password, verify_password

    previous = secrets.token_hex(16)
    replacement = secrets.token_hex(16)
    user = User(username=secrets.token_hex(8), password_hash=PasswordHasher(time_cost=1).hash(previous))
    db.add(user)
    db.commit()
    with app_stack["SessionLocal"]() as other:
        other.get(User, user.id).password_hash = hash_password(replacement)
        other.commit()

    with pytest.raises(errors.Unauthorized):
        auth.login(db, IP, user.username, previous)
    db.refresh(user)
    assert verify_password(replacement, user.password_hash)
    assert db.scalar(select(UserSession).filter_by(user_id=user.id)) is None


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "employee"}])
def test_policy_update_rechecks_admin_after_access_change(db, app_stack, change):
    import secrets

    from app.core.access_lock import lock_access
    from app.core.passwords import PasswordPolicy
    from app.core.principal import Principal
    from app.modules.access.application import passwords

    account = User(username=secrets.token_hex(8), role="admin", password_hash="disabled")
    db.add(account)
    db.commit()
    principal = Principal(account, None)
    with app_stack["SessionLocal"]() as other:
        lock_access(other)
        other.execute(User.__table__.update().where(User.id == account.id).values(**change))
        other.commit()

    with pytest.raises(errors.Forbidden):
        passwords.update_policy(db, principal, PasswordPolicy(min_length=13))
    assert passwords.store(db).policy() == PasswordPolicy()


def test_change_password_rejects_already_revoked_session(db, app_stack):
    import secrets

    from app.core.auth import Principal
    from app.core.identity import UserSession
    from app.core.security import hash_password
    from app.core.sessions import find_session, open_session, revoke_session

    original_hash = hash_password(DEMO_PASSWORD)
    user = User(username=secrets.token_hex(12), password_hash=original_hash)
    db.add(user)
    db.flush()
    token = open_session(db, user, None, verified_at=factor_now())
    db.commit()
    row = find_session(db, token)
    principal = Principal(user, None, session_id=row.id, factor_verified_at=row.factor_verified_at)
    with app_stack["SessionLocal"].begin() as other:
        revoke_session(other, row.id)

    with pytest.raises(errors.Unauthorized):
        auth.change_password(db, principal, DEMO_PASSWORD, secrets.token_hex(16))
    db.refresh(user)
    assert user.password_hash == original_hash
    assert db.scalar(select(UserSession.id).where(UserSession.user_id == user.id)) is None


def test_session_renewal_requires_second_factor(admin):
    with pytest.raises(errors.Unauthorized):
        auth._verified(admin)
