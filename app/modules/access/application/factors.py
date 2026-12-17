"""Переходы второго фактора. Все операции сериализуются по учётной записи."""

from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from typing import Never

from app.core.errors import Forbidden, TooManyRequests, Unauthorized
from app.core.operation import Commit, atomic
from app.core.passwords import PasswordWriter
from app.core.principal import Principal, SessionLimitReached
from app.core.role_policy import is_personal_admin
from app.core.time import now as clock

from ..ports.factors import Challenge, Crypto, FactorStore

_factory: Callable[[Commit], FactorStore]
_crypto: Crypto
_passwords: PasswordWriter


def configure(factory: Callable[[Commit], FactorStore], crypto: Crypto, passwords: PasswordWriter) -> None:
    global _factory, _crypto, _passwords
    _factory, _crypto, _passwords = factory, crypto, passwords


def store(db: Commit) -> FactorStore:
    return _factory(db)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def issue(s: FactorStore, p: Principal, purpose: str, now: datetime) -> str:
    token = token_urlsafe(32)
    s.add(
        digest(token),
        p.user.id,
        p.role,
        purpose,
        now + timedelta(seconds=900 if purpose == "activation_code" else 300),
    )
    return token


def password_ok(db: Commit, p: Principal, now: datetime) -> tuple[str, str]:
    s = store(db)
    uid = p.user.id
    if s.secret(uid):
        purpose = "verify"
    elif is_personal_admin(p) and s.owner(uid):
        purpose = "activate"
    else:
        raise Forbidden("Для подключения запросите приглашение")
    s.clear(uid)
    return purpose, issue(s, p, purpose, now)


def resolve(s: FactorStore, token: str, now: datetime, *purposes: str) -> tuple[Principal, Challenge]:
    key = digest(token)
    row = s.challenge(key)
    if not row:
        raise Unauthorized("Требуется повторный вход")
    p = s.lock(row.user_id)
    row = s.challenge(key)
    if not row or row.expires_at <= now or row.purpose not in purposes or row.role != p.role:
        raise Unauthorized("Требуется повторный вход")
    return p, row


def invalidate_pending(db: Commit, user_id: int) -> None:
    s = store(db)
    s.lock(user_id)
    s.clear(user_id, True)


def revoke_factor(db: Commit, user_id: int) -> None:
    invalidate_pending(db, user_id)
    s = store(db)
    s.replace(user_id, None, None)
    s.backups(user_id, [])


def begin_enrollment(db: Commit, user_id: int, now: datetime, *, invited: bool = False) -> str:
    s = store(db)
    p = s.lock(user_id)
    if s.secret(user_id):
        raise Forbidden("Устройство уже подключено")
    s.clear(user_id, True)
    return issue(s, p, "invite_setup" if invited else "setup", now)


def limit(s: FactorStore, uid: int, purpose: str, now: datetime) -> None:
    if s.limited(uid, purpose, now - timedelta(seconds=300)):
        raise TooManyRequests("Повторите попытку через пять минут")


def reject(s: FactorStore, uid: int, purpose: str, now: datetime) -> Never:
    s.failure(uid, purpose, now)
    raise Unauthorized("Неверный код")


@atomic(store)
def activate(db: Commit, token: str, code: str) -> str:
    s = store(db)
    now = clock()
    p, _ = resolve(s, token, now, "activate")
    uid = p.user.id
    limit(s, uid, "activate", now)
    row = s.challenge(digest(code))
    if (
        not is_personal_admin(p)
        or not s.owner(uid)
        or not row
        or row.user_id != uid
        or row.purpose != "activation_code"
        or row.expires_at <= now
    ):
        reject(s, uid, "activate", now)
    return begin_enrollment(db, uid, now)


@atomic(store)
def setup(db: Commit, token: str) -> dict[str, str]:
    s = store(db)
    p, row = resolve(s, token, clock(), "setup", "invite_setup", "replace")
    if not row.candidate:
        row.candidate = _crypto.generate()
    return _crypto.setup(row.candidate, p.user.username)


def rotate_backup_codes(db: Commit, user_id: int, now: datetime) -> list[str]:
    s = store(db)
    p = s.lock(user_id)
    if not is_personal_admin(p):
        raise Forbidden("Требуется администратор")
    codes = [token_urlsafe(18) for _ in range(10)]
    s.backups(user_id, [digest(c) for c in codes])
    s.audit(p, "factor_backup_rotate", f"user:{user_id}")
    return codes


@atomic(store)
def confirm(db: Commit, token: str, code: str) -> list[str] | None:
    s = store(db)
    now = clock()
    p, row = resolve(s, token, now, "setup", "invite_setup", "replace")
    uid = p.user.id
    limit(s, uid, "confirm", now)
    value = row.candidate
    if not value or bool(s.secret(uid)) != (row.purpose == "replace"):
        raise Unauthorized("Требуется повторная настройка")
    step = _crypto.match(_crypto.decrypt(value), code, now)
    if step is None:
        reject(s, uid, "confirm", now)
    s.clear(uid, True)
    s.replace(uid, value, step)
    s.revoke_all(uid)
    owner = s.owner(uid)
    if owner:
        owner.activated = True
    s.audit(p, "factor_confirm", f"user:{uid}")
    return rotate_backup_codes(db, uid, now) if is_personal_admin(p) else None


def check(s: FactorStore, uid: int, purpose: str, code: str, now: datetime) -> None:
    limit(s, uid, purpose, now)
    value = s.secret(uid)
    step = _crypto.match(_crypto.decrypt(value), code, now) if value else None
    if step is None or not s.consume_step(uid, step):
        reject(s, uid, purpose, now)


def verify_admin_factor(db: Commit, principal: Principal, code: str, now: datetime) -> None:
    s = store(db)
    uid = principal.user.id
    if not is_personal_admin(principal) or not is_personal_admin(s.lock(uid)):
        raise Forbidden("Требуется личный сеанс администратора")
    check(s, uid, "admin", code, now)


@atomic(store)
def rotate(db: Commit, p: Principal, code: str) -> list[str]:
    now = clock()
    verify_admin_factor(db, p, code, now)
    return rotate_backup_codes(db, p.user.id, now)


@atomic(store)
def backup(db: Commit, token: str, code: str) -> str:
    s = store(db)
    now = clock()
    p, _ = resolve(s, token, now, "verify")
    uid = p.user.id
    if not is_personal_admin(p):
        raise Forbidden("Требуется администратор")
    limit(s, uid, "backup", now)
    if not s.spend(uid, digest(code)):
        reject(s, uid, "backup", now)
    s.clear(uid)
    return issue(s, p, "replace", now)


@atomic(store)
def owner_command(db: Commit, command: str, key: str = "", password: str = "") -> list[str]:
    s = store(db)
    now = clock()
    p = s.sole_owner()
    uid = p.user.id
    owner = s.owner(uid)
    if not owner:
        raise Forbidden("Владелец не найден")
    result = []
    if command == "recover":
        if not owner.digest or not compare_digest(owner.digest, digest(key)):
            raise Unauthorized("Неверный ключ")
        _passwords.install(db, uid, password, now)
        s.revoke_all(uid)
        revoke_factor(db, uid)
        owner.activated = True
    elif command == "activate":
        if owner.activated or s.secret(uid):
            raise Forbidden("Первичная активация завершена")
    elif command != "init-recovery" or owner.digest:
        raise Forbidden("Ключ уже выдан")
    if command != "activate":
        new_key = token_urlsafe(32)
        owner.digest = digest(new_key)
        result.append("Аварийный ключ " + new_key)
    if command != "init-recovery":
        s.clear(uid, True)
        result.append("Код подключения " + issue(s, p, "activation_code", now))
    s.audit(p, "owner_" + command, f"user:{uid}")
    return result


@atomic(store)
def verify(db: Commit, token: str, code: str) -> tuple[Principal | None, str] | SessionLimitReached:
    s = store(db)
    now = clock()
    p, row = resolve(s, token, now, "verify")
    uid = p.user.id
    check(s, uid, "verify", code, now)
    s.clear(uid)
    if _passwords.expired(db, uid, now):
        return None, issue(s, p, "change_password", now)
    result = s.issue_verified(p, now, row.expires_at)
    if isinstance(result, SessionLimitReached):
        s.audit(p, "session_limit", f"user:{uid}")
        return result
    s.audit(p, "login", f"user:{p.user.username}")
    return p, result


@atomic(store)
def password(db: Commit, token: str, new_password: str) -> None:
    s = store(db)
    now = clock()
    p, _ = resolve(s, token, now, "change_password")
    uid = p.user.id
    from .contacts import invalidate

    _passwords.install(db, uid, new_password, now)
    invalidate(db, uid)
    s.clear(uid, True)
    s.revoke_all(uid)
    s.audit(p, "password_change", f"user:{uid}")


def status(db: Commit, token: str) -> str:
    _, row = resolve(store(db), token, clock(), "activate", "verify", "setup", "invite_setup", "replace", "change_password")
    return "setup" if row.purpose in ("replace", "invite_setup") else row.purpose
