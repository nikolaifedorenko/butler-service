import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select

from app.core.errors import Conflict
from app.core.identity import AccessGrant, AccessGroup, AccessGroupMember, User
from app.core.principal import Principal
from app.modules.access.adapters.rights import SqlRightsStore

URL = "/api/access/transfers/"
KEY = "stays.view"


@pytest.fixture
def pair(db):
    users = [User(username=secrets.token_hex(8), password_hash="disabled", role="employee") for _ in range(2)]
    db.add_all(users)
    db.flush()
    a, b = [u.id for u in users]
    db.add_all(
        [
            AccessGrant(user_id=a, permission=KEY, effect="allow"),
            AccessGrant(user_id=b, permission=KEY, effect="deny"),
        ]
    )
    db.commit()
    return dict(source_id=a, recipient_id=b, action="transfer", keys=[KEY])


def proposal(client, pair):
    response = client.post(URL + "preview", json=pair)
    assert response.status_code == 200
    result = response.json()
    return dict(pair, revision=result["revision"], confirmed=result["confirmations"])


def test_transfer_guards(admin_client, pair, db):
    body = proposal(admin_client, pair)
    assert admin_client.post(URL + "apply", json=dict(body, confirmed=[])).status_code == 409
    assert admin_client.post(URL + "apply", json=dict(body, action="copy")).status_code == 409
    assert admin_client.post(URL + "apply", json=body).status_code == 200
    assert admin_client.post(URL + "apply", json=body).status_code == 409
    admin = db.scalar(select(User.id).filter_by(username="admin"))
    for target in [admin, pair["source_id"]]:
        assert admin_client.post(URL + "preview", json=dict(pair, recipient_id=target)).status_code == 403
    db.get(User, pair["recipient_id"]).is_active = False
    db.commit()
    assert admin_client.post(URL + "preview", json=pair).status_code == 403


def test_changed_membership(admin_client, pair, db):
    body = proposal(admin_client, pair)
    group = AccessGroup(name=secrets.token_hex())
    db.add(group)
    db.flush()
    db.add(AccessGroupMember(group_id=group.id, user_id=pair["source_id"]))
    db.commit()
    assert admin_client.post(URL + "apply", json=body).status_code == 409


def test_transfer_audit_rollback(admin_client, pair, db, monkeypatch):
    body = proposal(admin_client, pair)

    def fail(*args):
        raise Conflict("audit failed")

    monkeypatch.setattr(SqlRightsStore, "audit", fail)
    assert admin_client.post(URL + "apply", json=body).status_code == 409
    assert proposal(admin_client, pair) == body


def test_double_transfer(admin_client, pair, app_stack):
    from app.modules.access.application.rights import TransferRequest, apply_transfer

    body = proposal(admin_client, pair)
    barrier = Barrier(2)

    def apply(_):
        with app_stack["SessionLocal"]() as db:
            admin = Principal(db.scalar(select(User).filter_by(username="admin")), None)
            barrier.wait(timeout=10)
            try:
                apply_transfer(db, admin, TransferRequest(**pair), body["revision"], body["confirmed"])
            except Conflict:
                return 409
            return 200

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(apply, range(2))) == [200, 409]


def test_delegation_does_not_allow_transfer_or_policy(pair, db):
    from app.core.errors import Forbidden
    from app.modules.access.application import passwords, rights
    from app.modules.access.domain.transfer import TransferRequest

    user = db.get(User, pair["source_id"])
    db.add(AccessGrant(user_id=user.id, permission="access.manage", effect="allow"))
    db.flush()
    admin = db.scalar(select(User).filter_by(username="admin"))
    for principal in (Principal(user, None), Principal(admin, None, impersonated=True)):
        with pytest.raises(Forbidden):
            rights.preview_transfer(db, principal, TransferRequest(**pair))
        with pytest.raises(Forbidden):
            passwords.read_policy(db, principal)


def test_transfer_rank_and_permissions(admin_client, pair, db):
    from app.core.identity import Role

    role = db.get(Role, "admin")
    previous = role.max_assignable_rank
    role.max_assignable_rank = -1
    db.commit()
    try:
        assert admin_client.post(URL + "preview", json=pair).status_code == 403
    finally:
        role.max_assignable_rank = previous
        db.commit()
    admin = db.scalar(select(User).filter_by(username="admin"))
    denied = AccessGrant(user_id=admin.id, permission=KEY, effect="deny")
    db.add(denied)
    db.commit()
    try:
        assert admin_client.post(URL + "preview", json=pair).status_code == 403
    finally:
        db.delete(denied)
        db.commit()


def test_copy_and_unknown_recipient(admin_client, pair):
    unknown = dict(pair, recipient_id=10**9)
    assert admin_client.post(URL + "preview", json=unknown).status_code == 404
    body = proposal(admin_client, dict(pair, action="copy"))
    assert admin_client.post(URL + "apply", json=body).status_code == 200
    assert proposal(admin_client, pair)["confirmed"] == []
