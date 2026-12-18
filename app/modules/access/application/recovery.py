from datetime import datetime, timedelta

from app.core.errors import Conflict
from app.core.operation import Commit, atomic
from app.core.principal import Account, Principal
from app.core.security import token_digest

from ..ports.grants import Grants
from .contacts import invalidate, store
from .invitations import approved

PURPOSES = ("password", "device", "both")


def _require_activation(repo: Grants, user: Account) -> None:
    if user.password_hash is None or not repo.has_factor(user.id):
        raise Conflict("Активация не завершена. Запросите новое приглашение у администратора.")


@atomic(store)
def approve(
    db: Commit,
    actor: Principal,
    employee_id: int,
    purpose: str,
    personal: bool,
    code: str,
    decision: str | None,
    now: datetime,
) -> dict:
    from .factors import verify_admin_factor

    repo = store(db)
    user = repo.target(actor, employee_id)
    verify_admin_factor(db, actor, code, now)
    _require_activation(repo, user)
    uid = user.id
    if purpose == "both":
        if not decision:
            repo.revoke(uid, "decision")
            repo.create_grant(uid, "decision", now + timedelta(minutes=15), actor.user.id, personal)
            repo.audit(actor, "recovery_check", f"user:{uid}")
            return {"token": None, "code": None, "repeat": True}
        repo.consume_decision(uid, actor.user.id, personal, now)
    repo.revoke(uid, "decision", *PURPOSES)
    token, _ = repo.create_grant(uid, purpose, now + timedelta(minutes=15), personal=personal)
    if not personal:
        repo.email(approved(repo, uid, "email"), "recover", token)
    repo.audit(actor, "recovery_approve", f"user:{uid}", {"purpose": purpose, "personal": personal})
    return {"token": token if personal else None, "code": None}


@atomic(store)
def recover(db: Commit, token: str, password: str | None, now: datetime) -> str | None:
    from .factors import begin_enrollment, revoke_factor
    from .passwords import install

    repo = store(db)
    user, grant = repo.lookup(token, PURPOSES, now)
    _require_activation(repo, user)
    purpose = grant.purpose
    repo.consume(token_digest(token), purpose, now)
    if purpose != "device":
        if not password:
            raise Conflict("Требуется новый пароль")
        install(db, user.id, password, now)
    elif password is not None:
        raise Conflict("Замена устройства не меняет пароль")
    invalidate(db, user.id)
    repo.revoke_all(user.id)
    repo.audit(Principal(user, None), "recovery_complete", f"user:{user.id}", {"purpose": purpose})
    if purpose != "password":
        revoke_factor(db, user.id)
        return begin_enrollment(db, user.id, now)
    return None


@atomic(store)
def request(db: Commit, username: str) -> None:
    store(db).request_recovery(username)
