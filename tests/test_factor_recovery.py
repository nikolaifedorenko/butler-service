from app.bootstrap.owner import main


def test_requires_tty(monkeypatch):
    import pytest

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit):
        main(["activate"])


def test_backup_replacement(client, db, monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    import pyotp

    from app.core.identity import User
    from app.core.security import hash_password
    from app.modules.access.application import factors
    from tests.conftest import DEMO_PASSWORD

    now = datetime.now(UTC)
    monkeypatch.setattr(factors, "clock", lambda: now)
    username = secrets.token_hex(10)
    user = User(username=username, role="admin", password_hash=hash_password(DEMO_PASSWORD))
    db.add(user)
    db.flush()
    token = factors.begin_enrollment(db, user.id, now)
    db.commit()
    client.cookies.set("factor_challenge", token, domain="testserver.local")

    def post(action, code=None):
        return client.post("/api/auth/factor/" + action, json={"code": code} if code else None)

    def confirm():
        key = post("setup").json()["manual_key"]
        codes = post("confirm", pyotp.TOTP(key).at(now)).json()["backup_codes"]
        assert len(set(codes)) == 10
        assert post("setup").status_code == 401
        return codes

    codes = confirm()
    assert post("backup", codes[0]).status_code == 401
    assert client.post("/api/auth/login", json={"username": username, "password": DEMO_PASSWORD}).status_code == 200
    assert post("backup", codes[0]).status_code == 200
    now += timedelta(seconds=299)
    assert client.get("/api/auth/factor/status").json() == {"next": "setup"}
    assert confirm() != codes
    assert client.post("/api/auth/login", json={"username": username, "password": DEMO_PASSWORD}).status_code == 200
    assert post("backup", codes[1]).status_code == 401


def test_owner_emergency(app_stack, client, monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    import pyotp
    import pytest
    from sqlalchemy import select, update
    from sqlalchemy.orm import Session

    from app.core.db import engine, get_db
    from app.core.errors import Forbidden, Unauthorized
    from app.core.identity import OwnerRecovery, User, UserFactor
    from app.core.principal import Principal
    from app.modules.access.adapters.factors import SqlFactorStore
    from app.modules.access.application import factors

    # Любые фиксации консоли остаются внутри внешней тестовой транзакции.
    with engine.connect() as connection:
        connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
            owner = db.get_one(OwnerRecovery, 1)
            admin = db.get_one(User, owner.user_id)
            db.execute(update(User).where(User.id != admin.id, User.role == "admin").values(role="employee"))
            factors.revoke_factor(db, admin.id)
            owner.activated = False
            owner.digest = None
            db.commit()
            now = datetime.now(UTC)
            monkeypatch.setattr(factors, "clock", lambda: now)

            def issue(command):
                return factors.owner_command(db, command)[0].split()[-1]

            def start(code):
                _, token = factors.password_ok(db, Principal(admin, None), now)
                db.commit()
                return factors.activate(db, token, code)

            other = User(username=secrets.token_hex(16), role="admin", password_hash="!")
            db.add(other)
            db.commit()
            with pytest.raises(Forbidden, match="единственный"):
                issue("activate")
            admin.role = "employee"
            db.commit()
            with pytest.raises(Forbidden, match="Владелец"):
                issue("activate")
            admin.role = "admin"
            other.role = "employee"
            db.commit()
            key = issue("init-recovery")
            with pytest.raises(Forbidden):
                issue("init-recovery")
            first = issue("activate")
            now += timedelta(seconds=900)
            with pytest.raises(Unauthorized):
                start(first)
            old = start(issue("activate"))
            secret = factors.setup(db, old)["manual_key"]
            code = issue("activate")
            with pytest.raises(Unauthorized):
                factors.confirm(db, old, pyotp.TOTP(secret).at(now))
            now += timedelta(seconds=899)
            monkeypatch.setitem(app_stack["app"].dependency_overrides, get_db, lambda: db)
            _, pending = factors.password_ok(db, Principal(admin, None), now)
            db.commit()
            client.cookies.set("factor_challenge", pending, domain="testserver.local")
            response = client.post("/api/auth/factor/activate", json={"code": code})
            assert response.json() == {"next": "setup"}
            token = client.cookies["factor_challenge"]
            assert token != pending
            assert client.get("/api/auth/me").status_code == 401
            secret = factors.setup(db, token)["manual_key"]
            assert len(factors.confirm(db, token, pyotp.TOTP(secret).at(now))) == 10
            with pytest.raises(Forbidden):
                issue("activate")
            password = secrets.token_hex(20)
            with pytest.raises(Unauthorized):
                factors.owner_command(db, "recover", "wrong", password)

            def snapshot():
                return db.execute(
                    select(User.password_hash, OwnerRecovery.digest, UserFactor.secret)
                    .join_from(User, OwnerRecovery, OwnerRecovery.user_id == User.id)
                    .join_from(User, UserFactor, UserFactor.user_id == User.id)
                ).one()

            before = snapshot()

            def broken(*args):
                raise RuntimeError("audit")

            with monkeypatch.context() as patch:
                patch.setattr(SqlFactorStore, "audit", broken)
                with pytest.raises(RuntimeError, match="audit"):
                    factors.owner_command(db, "recover", key, password)
            assert snapshot() == before
            assert len(factors.owner_command(db, "recover", key, password)) == 2
            assert db.get(UserFactor, admin.id) is None
            with pytest.raises(Unauthorized):
                factors.owner_command(db, "recover", key, password)
            with pytest.raises(Forbidden):
                issue("activate")
        connection.rollback()


def test_demote_promote(db, admin_client, client, monkeypatch):
    from sqlalchemy import select

    from app.core.identity import User
    from tests.conftest import DEMO_PASSWORD
    from tests.factor_helpers import login_with_factor, next_code

    employee = next(x for x in admin_client.get("/api/employees").json() if x.get("username") == "sokolova")
    path = f"/api/employees/{employee['id']}"

    def change(role):
        body = {key: employee[key] for key in ("full_name", "position", "schedule_group", "hired_at")}
        assert admin_client.put(path, json={**body, "role": role}).status_code == 200

    payload = {"username": "sokolova", "password": DEMO_PASSWORD}
    try:
        change("admin")
        assert login_with_factor(client, json=payload).status_code == 200
        code = next_code("sokolova", monkeypatch)
        rotated = client.post("/api/auth/factor/backup/rotate", json={"code": code})
        assert rotated.status_code == 200
        assert client.post("/api/auth/factor/backup/rotate", json={"code": code}).status_code == 401
        old = rotated.json()["backup_codes"][0]
        change("employee")
        assert client.get("/api/auth/me").status_code == 401
        change("admin")
        assert client.post("/api/auth/login", json=payload).status_code == 200
        assert client.post("/api/auth/factor/backup", json={"code": old}).status_code == 401
    finally:
        change(employee["role"])
    assert db.scalar(select(User.role).where(User.username == "sokolova")) == employee["role"]


def test_role_change_holds_user_lock_before_revocation(admin_client, db, app_stack, monkeypatch):
    import pytest
    from sqlalchemy import select
    from sqlalchemy.exc import OperationalError

    from app.core.identity import User
    from app.modules.employees.adapters.store import SqlEmployeeStore

    target = next(e for e in admin_client.get("/api/employees").json() if e.get("username") == "sokolova")
    path = f"/api/employees/{target['id']}"
    body = {key: target[key] for key in ("full_name", "position", "schedule_group", "hired_at")}
    original = SqlEmployeeStore.revoke_backup_codes
    checked = []

    def probe(store, uid):
        with app_stack["SessionLocal"]() as concurrent:
            with pytest.raises(OperationalError) as exc:
                concurrent.scalar(select(User).filter_by(id=uid).with_for_update(key_share=True, nowait=True))
            assert exc.value.orig.pgcode == "55P03"
            checked.append(uid)
        original(store, uid)

    with monkeypatch.context() as patch:
        patch.setattr(SqlEmployeeStore, "revoke_backup_codes", probe)
        assert admin_client.put(path, json={**body, "role": "supervisor"}).status_code == 200
    assert admin_client.put(path, json={**body, "role": target["role"]}).status_code == 200
    assert checked == [db.scalar(select(User.id).filter_by(username="sokolova"))]
