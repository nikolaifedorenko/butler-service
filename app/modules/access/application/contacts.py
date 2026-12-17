from collections.abc import Callable
from datetime import datetime, timedelta

from app.core.errors import Conflict
from app.core.operation import Commit, atomic
from app.core.principal import Principal
from app.core.security import token_digest

from ..domain.grants import valid
from ..ports.grants import Grants

_factory: Callable[[Commit], Grants]


def configure(factory: Callable[[Commit], Grants]) -> None:
    global _factory
    _factory = factory


def store(db: Commit) -> Grants:
    return _factory(db)


def invalidate(db: Commit, uid: int, *purposes: str) -> None:
    from .factors import invalidate_pending

    store(db).revoke(uid, *purposes)
    invalidate_pending(db, uid)


@atomic(store)
def request_contact(
    db: Commit, actor: Principal, employee_id: int, channel: str, email: str | None, now: datetime
) -> dict:
    repo = store(db)
    uid = repo.target(actor, employee_id).id
    row = repo.contact(uid, channel, True)
    row.version += 1
    row.verified_at = row.approved_at = None
    row.value = email
    invalidate(db, uid, channel, "invite", "password", "device", "both", "decision", "replace")
    token, _ = repo.create_grant(uid, channel, now + timedelta(minutes=15), row.version)
    if email:
        repo.email(email, "email", token)
    repo.audit(actor, "contact_request", f"user:{uid}", {"channel": channel, "version": row.version})
    return {"version": row.version, "start": None if email else f"/start {token}"}


def confirm(db: Commit, token: str, channel: str, chat_id: int | None, now: datetime) -> bool:
    repo = store(db)
    try:
        user, grant = repo.lookup(token, (channel,), now)
        row = repo.contact(user.id, channel)
        if not valid(row.version, grant.version, grant.expires_at, now):
            return False
        repo.consume(token_digest(token), channel, now)
    except Conflict:
        return False
    value = str(chat_id) if chat_id else row.value
    ok = bool(value and repo.verify(user.id, channel, value, now))
    repo.audit(Principal(user, None), "contact_verify", f"user:{user.id}", {"channel": channel, "ok": ok})
    return ok


def confirm_telegram(db: Commit, token: str, chat_id: int, now: datetime) -> bool:
    return type(chat_id) is int and chat_id > 0 and confirm(db, token, "telegram", chat_id, now)


@atomic(store)
def verify_email(db: Commit, token: str, now: datetime) -> None:
    if not confirm(db, token, "email", None, now):
        raise Conflict("Заявка недействительна")


@atomic(store)
def approve(
    db: Commit, actor: Principal, employee_id: int, channel: str, version: int, code: str, now: datetime
) -> None:
    from .factors import verify_admin_factor

    repo = store(db)
    uid = repo.target(actor, employee_id).id
    row = repo.contact(uid, channel)
    if row.version != version or not row.verified_at or row.approved_at:
        raise Conflict("Сверьте актуальную версию подтверждённого контакта")
    verify_admin_factor(db, actor, code, now)
    row.approved_at = now
    repo.audit(actor, "contact_approve", f"user:{uid}", {"channel": channel, "version": version})


def review(db: Commit, actor: Principal, employee_id: int, channel: str) -> dict:
    repo = store(db)
    uid = repo.target(actor, employee_id).id
    row = repo.contact(uid, channel)
    if not row.value or not row.verified_at:
        raise Conflict("Сотрудник ещё не подтвердил контакт")
    return {"value": row.value, "version": row.version}
