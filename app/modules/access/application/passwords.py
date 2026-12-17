from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime

from app.core.errors import Forbidden, Validation
from app.core.operation import Commit, atomic
from app.core.passwords import PasswordPolicy
from app.core.principal import Principal
from app.core.security import hash_password, initial_password, verify_password

from ..domain.passwords import is_expired, validate_new
from ..ports.passwords import PasswordStore
from .rights import rights_store

_factory: Callable[[Commit], PasswordStore]


def set_password_store(factory: Callable[[Commit], PasswordStore]) -> None:
    global _factory
    _factory = factory


def store(db: Commit) -> PasswordStore:
    return _factory(db)


def install(db: Commit, user_id: int, password: str, now: datetime) -> None:
    repo = store(db)
    policy = repo.policy(lock=True)
    validate_new(password, policy)
    current, _ = repo.current(user_id, lock=True)
    count = policy.history_count
    if count and any(h and verify_password(password, h) for h in [current, *repo.history(user_id, count)]):
        raise Validation("Этот пароль уже использовался")
    repo.replace(user_id, hash_password(password), now, count)


def prepare(db: Commit, password: str) -> str:
    validate_new(password, store(db).policy(lock=True))
    return hash_password(password)


def expired(db: Commit, user_id: int, now: datetime) -> bool:
    repo = store(db)
    return is_expired(repo.current(user_id, lock=False)[1], now, repo.policy())


def initial(db: Commit) -> str:
    return initial_password(store(db).policy(lock=True))


def _authorize(db: Commit, principal: Principal) -> None:
    if (
        not principal.is_admin
        or not principal.user.is_active
        or "access.manage" not in rights_store(db).principal_permissions(principal)
    ):
        raise Forbidden("Доступно только администратору от своего имени")


def read_policy(db: Commit, principal: Principal) -> PasswordPolicy:
    _authorize(db, principal)
    return store(db).policy()


@atomic(rights_store)
def update_policy(db: Commit, principal: Principal, policy: PasswordPolicy) -> PasswordPolicy:
    _authorize(db, principal)
    store(db).save(policy)
    rights_store(db).audit(principal, "password_policy_update", "password_policy", asdict(policy))
    return policy
