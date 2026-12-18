from datetime import datetime

from app.core.errors import Conflict
from app.core.operation import Commit, atomic
from app.core.principal import Principal
from app.core.security import token_digest

from ..domain.grants import installation_required, invitation_until
from ..ports.grants import Grants
from .contacts import store


def approved(repo: Grants, uid: int, channel: str) -> str:
    row = repo.contact(uid, channel)
    if not row.value or not row.verified_at or not row.approved_at:
        raise Conflict("Нет утверждённого контакта")
    return row.value


@atomic(store)
def invite(db: Commit, actor: Principal, employee_id: int, personal: bool, now: datetime) -> dict:
    repo = store(db)
    uid = repo.target(actor, employee_id, True).id
    if repo.has_factor(uid):
        raise Conflict("Устройство уже подключено. Используйте восстановление.")
    repo.cancel_invite(uid)
    token, grant = repo.create_grant(uid, "invite", invitation_until(now), personal=personal)
    if personal:
        code = repo.set_code(grant, now)
    else:
        approved(repo, uid, "telegram")
        repo.email(approved(repo, uid, "email"), "invite", token)
        code = None
    repo.audit(actor, "invite", f"user:{uid}", {"personal": personal})
    return {"token": token if personal else None, "code": code}


@atomic(store)
def revoke(db: Commit, actor: Principal, employee_id: int) -> None:
    repo = store(db)
    uid = repo.target(actor, employee_id, True).id
    if repo.has_factor(uid):
        raise Conflict("Устройство уже подключено. Используйте восстановление.")
    repo.cancel_invite(uid)
    repo.audit(actor, "invite_revoke", f"user:{uid}")


@atomic(store)
def send_code(db: Commit, token: str, now: datetime) -> None:
    repo = store(db)
    user, grant = repo.lookup(token, ("invite",), now)
    if grant.personal or (grant.code_until and grant.code_until > now):
        raise Conflict("Код уже выдан")
    repo.send_telegram(int(approved(repo, user.id, "telegram")), repo.set_code(grant, now))
    repo.audit(Principal(user, None), "invite_send", f"user:{user.id}")


@atomic(store)
def activate(db: Commit, token: str, code: str, password: str | None, now: datetime) -> str:
    from .factors import begin_enrollment
    from .passwords import install

    repo = store(db)
    user, grant = repo.lookup(token, ("invite",), now)
    repo.check_code(grant, code, now)
    repo.consume(token_digest(token), "invite", now)
    if installation_required(user.password_hash is not None, password) and password:
        install(db, user.id, password, now)
    repo.audit(Principal(user, None), "invite_activate", f"user:{user.id}")
    return begin_enrollment(db, user.id, now, invited=True)
