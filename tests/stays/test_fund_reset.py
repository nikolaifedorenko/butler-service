"""Начальная загрузка фонда — «заменить всё» (спецификация stays-fund-versions §9.3, §13).

Замена стирает данные шахматки во всей тестовой базе, а она общая для прогона: фикстура
_restore снимает все строки таблиц шахматки до теста и возвращает их после — следующие
тесты видят демо-данные как были. Копии пишутся во временный каталог."""
from __future__ import annotations

import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue
from time import monotonic, sleep

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, func, insert, select, text, update

from app.core.audit import AuditLog
from app.core.db import Base
from app.core.identity import User
from app.modules.fund.application import fund_xlsx as fx
from app.modules.fund.application.fund_drafts import FundFileError
from app.modules.fund.application.fund_versions import INITIAL_DATE
from app.modules.fund.models import FundVersion, GroupState, UnitState
from app.modules.guests.models import CustomField, Guest
from app.modules.stays.adapters import backups, replacement
from app.modules.stays.adapters.orm import (
    CoverageLine,
    Escort,
    Label,
    Ooo,
    Reservation,
    ReservationEditLease,
    StaysSettings,
)
from app.modules.stays.application import fund_reset as fr
from app.modules.tasks.adapters.orm import Task

from .helpers import API

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ── фикстуры ───────────────────────────────────────────────────────────────


def _rows(s, model) -> list[dict]:
    return [dict(r._mapping) for r in s.execute(select(model.__table__))]


@pytest.fixture(autouse=True)
def _restore(app_stack, tmp_path, monkeypatch):
    """Строки всех таблиц шахматки до теста → после теста ровно они (и in_production)."""
    from app.core.db import SessionLocal

    monkeypatch.setattr(backups, "BACKUP_DIR", tmp_path / "backups")
    with SessionLocal() as s:
        saved = {m: _rows(s, m) for m in replacement.WIPE}
        in_prod = s.get(StaysSettings, 1).in_production
    yield
    with SessionLocal() as s:
        fr.wipe(s)
        for m in reversed(replacement.WIPE):          # сначала те, на кого ссылаются
            rows = saved[m]
            if not rows:
                continue
            if m is GroupState:
                s.execute(insert(m.__table__), [{**r, "parent_id": None} for r in rows])
                for r in rows:
                    if r["parent_id"] is not None:
                        s.execute(update(GroupState).where(GroupState.version_id == r["version_id"],
                                                           GroupState.group_id == r["group_id"])
                                  .values(parent_id=r["parent_id"]))
            elif m is FundVersion:
                s.execute(insert(m.__table__), [{**r, "base_version_id": None} for r in rows])
                for r in rows:
                    if r["base_version_id"] is not None:
                        s.execute(update(FundVersion).where(FundVersion.id == r["id"])
                                  .values(base_version_id=r["base_version_id"]))
            else:
                s.execute(insert(m.__table__), rows)
        s.get(StaysSettings, 1).in_production = in_prod
        s.commit()


def _export(c) -> bytes:
    r = c.get(f"{API}/fund/export", params={"date": fr.local_date().isoformat()})
    assert r.status_code == 200, r.text
    return r.content


def _edit(data: bytes, fn) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    fn(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _no_ids(data: bytes) -> bytes:
    def clear(wb):
        for name in (fx.SHEET_CATEGORIES, fx.SHEET_TREE, fx.SHEET_FLAGS, fx.SHEET_UNITS):
            ws = wb[name]
            for r in range(2, ws.max_row + 1):
                ws.cell(r, 1).value = None
    return _edit(data, clear)


def _preview(c, data: bytes):
    return c.post(f"{API}/fund/reset", params={"preview": 1}, files={"file": ("fund.xlsx", data, XLSX)})


def _reset(c, data: bytes, fingerprint: str, confirm: str = fr.CONFIRM_WORD):
    return c.post(f"{API}/fund/reset", data={"confirm": confirm, "fingerprint": fingerprint},
                  files={"file": ("real-fund.xlsx", data, XLSX)})


def _counts(db) -> dict:
    db.expire_all()
    return fr.reset_counts(db)


def _backups() -> list[str]:
    d = backups.BACKUP_DIR
    return sorted(os.listdir(d)) if d.exists() else []


@pytest.fixture
def create_linked_task(admin_client, db):
    ids = []
    employee_id = db.scalar(select(User.employee_id).where(User.username == "ivanov"))
    assert employee_id is not None

    def create(source):
        response = admin_client.post("/api/tasks", json={
            "title": "Проверка связи перед заменой фонда",
            "assignee_id": employee_id,
            "due_at": "2099-12-30T12:30",
            "source": source,
        })
        assert response.status_code == 200, response.text
        task_id = response.json()["id"]
        ids.append(task_id)
        return task_id

    yield create
    db.execute(delete(Task).where(Task.id.in_(ids)))
    db.commit()


# ── права и состояние модуля ───────────────────────────────────────────────


def _stays_table(name: str) -> bool:
    """Таблица данных шахматки: сами модули stays, fund и guests."""
    return name.startswith(("stays_", "fund_", "guests_")) or name == "guests"


def test_reset_tables_cover_whole_stays_schema():
    """Для каждой таблицы явно указано, что с ней делает замена фонда."""
    stays = {t for t in Base.metadata.tables if _stays_table(t)}
    wipe = {m.__tablename__ for m in replacement.WIPE}
    keep = {m.__tablename__ for m in replacement.KEEP}
    ephemeral = {m.__tablename__ for m in replacement.DELETE_WITH_BOOKINGS}
    assert not (wipe & keep or wipe & ephemeral or keep & ephemeral)
    assert wipe | keep | ephemeral == stays, stays ^ (wipe | keep | ephemeral)
    assert keep == {"stays_settings", "stays_labels", "guests_fields", "stays_escorts", "fund_category_kinds",
                    "fund_flag_groups", "guests_vip_codes"}


def test_reset_requires_stays_reset_perm(manager_role_client, admin_client, db):
    """Менеджер (stays.setup есть, stays.reset — только у администратора) — 403 везде."""
    data = _export(manager_role_client)
    before = _counts(db)
    c = manager_role_client
    assert _preview(c, data).status_code == 403
    assert _reset(c, data, fr.fingerprint(fr.reset_state(db))).status_code == 403
    assert c.put(f"{API}/fund/in-production", json={"value": True}).status_code == 403
    assert c.get(f"{API}/fund/backups/stays-20261028-120000.xlsx").status_code == 403
    assert _counts(db) == before
    assert _preview(admin_client, data).status_code == 200


def test_reset_blocked_in_production_409(admin_client, db):
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    r = c.put(f"{API}/fund/in-production", json={"value": True})
    assert r.status_code == 200 and r.json() == {"in_production": True}
    assert c.get(f"{API}/fund").json()["in_production"] is True
    before = _counts(db)
    assert _preview(c, data).status_code == 409
    r = _reset(c, data, fp)
    assert r.status_code == 409 and "эксплуатации" in r.json()["detail"]
    assert _counts(db) == before and _backups() == []
    # выключить обратно — тоже администратор, с записью в аудит
    assert c.put(f"{API}/fund/in-production", json={"value": False}).json() == {"in_production": False}
    logs = db.scalars(select(AuditLog.payload).where(AuditLog.action == "stays_in_production")
                      .order_by(AuditLog.id.desc()).limit(2)).all()
    assert logs == [{"from": True, "to": False}, {"from": False, "to": True}]
    assert _preview(c, data).status_code == 200


def test_reset_wrong_confirm_422(admin_client, db):
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    before = _counts(db)
    for word in ("", "заменить", "ЗАМЕНИТЬ ", "REPLACE"):
        r = _reset(c, data, fp, confirm=word)
        assert r.status_code == 422, (word, r.text)
        assert "ЗАМЕНИТЬ" in r.json()["detail"]
    assert _counts(db) == before and _backups() == []


def test_reset_checks_under_module_lock(admin_client, db, monkeypatch):
    """Состояние для отпечатка читается под замком и в предпросмотре, и при замене."""
    calls: list[str] = []
    state = fr.reset_state(db)
    real_lock, real_state = fr.lock_module, fr.reset_state
    monkeypatch.setattr(fr, "lock_module", lambda s: (calls.append("lock"), real_lock(s)))
    monkeypatch.setattr(fr, "reset_state", lambda s: (calls.append("state"), real_state(s))[1])
    data = _export(admin_client)
    assert _preview(admin_client, data).status_code == 200
    assert calls == ["lock", "state"]
    calls.clear()
    parsed, errors = fx.parse_fund(data)
    assert not errors
    with pytest.raises(fr.FundError, match="ЗАМЕНИТЬ"):
        fr.initial_load(db, parsed, None, state, confirm="нет", workbook=data)
    assert calls == ["lock"]
    calls.clear()
    with pytest.raises(fr.FundConflict):
        fr.initial_load(db, parsed, None, {"units": -1}, confirm=fr.CONFIRM_WORD, workbook=data)
    assert calls == ["lock", "state"]
    db.rollback()


# ── плохой файл ────────────────────────────────────────────────────────────


def test_reset_bad_file_deletes_nothing(admin_client, db):
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    before = _counts(db)

    def bad_category(wb):
        wb[fx.SHEET_UNITS].cell(2, 3).value = "НЕТ-ТАКОЙ"
    bad = _edit(data, bad_category)
    for r in (_preview(c, bad), _reset(c, bad, fp), _reset(c, b"not an xlsx", fp)):
        assert r.status_code == 422, r.text
        assert r.json()["errors"]
    errs = _reset(c, bad, fp).json()["errors"]
    assert errs[0]["sheet"] == fx.SHEET_UNITS and errs[0]["row"] == 2 and "НЕТ-ТАКОЙ" in errs[0]["message"]

    def bad_weight(wb):
        wb[fx.SHEET_CATEGORIES].cell(2, 5).value = 5000
    r = _reset(c, _edit(data, bad_weight), fp)
    assert r.status_code == 422 and r.json()["errors"][0]["sheet"] == fx.SHEET_CATEGORIES
    assert _counts(db) == before and _backups() == []


def test_reset_plan_rejects_unknown_refs_without_keyerror(admin_client, db):
    """Разобранный файл, собранный не parse_fund: неизвестные категория, узел и флаг объекта —
    ошибки файла (FileError), а не KeyError в seed_initial; ничего не удалено."""
    data = _export(admin_client)
    parsed, _ = fx.parse_fund(data)
    u = parsed.units[0]
    u.category_code, u.group_path, u.flags = "НЕТ", ("Нет", "узла"), frozenset({"нет-флага"})
    before = _counts(db)
    with pytest.raises(FundFileError) as e:
        fr.initial_load(db, parsed, None, fr.reset_state(db), confirm=fr.CONFIRM_WORD, workbook=data)
    msgs = " ".join(x.message for x in e.value.errors)
    assert "категория «НЕТ»" in msgs and "узел «Нет / узла»" in msgs and "флаг «нет-флага»" in msgs
    db.rollback()
    assert _counts(db) == before and _backups() == []


# ── замена ─────────────────────────────────────────────────────────────────


def test_reset_backup_written_before_delete(admin_client, db, monkeypatch):
    c = admin_client
    data = _export(c)
    unit = db.scalar(select(UnitState.unit_id).limit(1))
    db.add(Ooo(unit_id=unit, start=fr.local_date(), end=fr.local_date(), reason="ремонт-резерв"))
    db.commit()
    hold = db.scalar(select(Ooo).where(Ooo.reason == "ремонт-резерв"))
    cover = db.scalar(select(CoverageLine).limit(1))
    assert cover is not None, "в демо есть назначения батлеров"
    today = fr.local_date()
    future = db.scalar(select(FundVersion).where(FundVersion.valid_from > today, FundVersion.status == "published"))
    assert future is not None, "в демо есть будущая версия фонда"
    future_label = db.scalar(select(UnitState.label).where(UnitState.version_id == future.id).limit(1))
    tables = {m.__tablename__: len(_rows(db, m)) for m in replacement.WIPE}
    names = replacement.raw_sheet_names()
    before = _counts(db)
    assert before["reservations"] and before["guests"]
    fp = _preview(c, data).json()["fingerprint"]
    reservation_id = db.scalar(select(Reservation.id).limit(1))
    lease = c.post(f"{API}/reservations/{reservation_id}/edit-lease")
    assert lease.status_code == 200, lease.text
    seen: dict = {}
    sheet_of = names
    real_wipe = fr.wipe

    def checked_wipe(s):
        names = _backups()
        assert len(names) == 1 and backups.BACKUP_NAME.fullmatch(names[0]), names   # без «.part»
        wb = load_workbook(backups.BACKUP_DIR / names[0])
        assert wb.sheetnames == ["Категории", "Дерево", "Флаги", "Объекты", "Списки", "Брони", "Гости", "Связи задач",
                                 *[sheet_of[m.__tablename__] for m in replacement.WIPE]]
        seen["raw"] = {t: wb[sheet_of[t]].max_row - 1 for t in tables}
        rows = {t: [[x.value for x in r] for r in wb[sheet_of[t]].iter_rows()] for t in
                ("stays_ooo", "stays_coverage", "fund_unit_states")}
        seen["hold"] = [r for r in rows["stays_ooo"][1:] if r[0] == hold.id]
        seen["cover"] = [r for r in rows["stays_coverage"][1:] if r[0] == cover.id]
        head = rows["fund_unit_states"][0]
        seen["future"] = [r for r in rows["fund_unit_states"][1:]
                          if r[head.index("version_id")] == future.id and r[head.index("label")] == future_label]
        seen["reservations"] = wb["Брони"].max_row - 1
        seen["guests"] = wb["Гости"].max_row - 1
        seen["units"] = wb["Объекты"].max_row - 1
        wb.close()
        seen["db"] = fr.reset_counts(s)          # данные ещё на месте
        real_wipe(s)
    monkeypatch.setattr(fr, "wipe", checked_wipe)
    r = _reset(c, data, fp)
    assert r.status_code == 200, r.text
    assert db.get(ReservationEditLease, reservation_id) is None
    body = r.json()
    assert seen["raw"] == tables                 # по листу на каждую удаляемую таблицу, все строки
    assert len(seen["hold"]) == 1 and "ремонт-резерв" in seen["hold"][0] and "AM" in seen["hold"][0]
    assert len(seen["cover"]) == 1 and cover.employee_id in seen["cover"][0]
    assert cover.day.isoformat() in seen["cover"][0]
    assert len(seen["future"]) == 1
    assert seen["db"] == before
    assert seen["reservations"] == before["reservations"] and seen["guests"] == before["guests"]
    assert seen["units"] == len(fx.parse_fund(data)[0].units)
    assert body["deleted"] == before and backups.BACKUP_NAME.fullmatch(body["backup"])
    assert body["backup_url"] == f"{API}/fund/backups/{body['backup']}"
    assert "get" in c.app.openapi()["paths"][f"{API}/fund/backups/{{name}}"]
    got = c.get(body["backup_url"])
    assert got.status_code == 200 and got.content == (backups.BACKUP_DIR / body["backup"]).read_bytes()
    log = db.scalars(select(AuditLog).where(AuditLog.action == "stays_reset", AuditLog.target == "stays")
                     .order_by(AuditLog.id.desc())).first()
    assert body["backup"] in json.dumps(log.payload, ensure_ascii=False) and "real-fund.xlsx" in json.dumps(log.payload, ensure_ascii=False)


def test_reset_preserves_task_links_in_backup(admin_client, create_linked_task, db, monkeypatch):
    data = _export(admin_client)
    guest_id = db.scalar(select(Guest.id).order_by(Guest.id).limit(1))
    reservation_id = db.scalar(select(Reservation.id).order_by(Reservation.id).limit(1))
    guest_task = create_linked_task({"kind": "guest", "guest_id": guest_id})
    reservation_task = create_linked_task({"kind": "reservation", "reservation_id": reservation_id})
    unlinked_task = create_linked_task(None)
    preview = _preview(admin_client, data).json()
    wipe = fr.wipe

    def check_backup_before_wipe(session):
        filename, = _backups()
        workbook = load_workbook(backups.BACKUP_DIR / filename)
        try:
            assert list(workbook["Связи задач"].values) == [
                ("ID задачи", "ID гостя", "ID брони"),
                (guest_task, guest_id, None),
                (reservation_task, None, reservation_id),
            ]
        finally:
            workbook.close()
        wipe(session)

    monkeypatch.setattr(fr, "wipe", check_backup_before_wipe)
    try:
        response = _reset(admin_client, data, preview["fingerprint"])
    finally:
        monkeypatch.setattr(fr, "wipe", wipe)
    assert response.status_code == 200, response.text
    assert preview["detached_tasks"] == response.json()["detached_tasks"] == 2
    tasks = db.scalars(select(Task).where(Task.id.in_([guest_task, reservation_task, unlinked_task]))).all()
    assert len(tasks) == 3
    assert all(task.source_guest_id is None and task.source_reservation_id is None for task in tasks)


@pytest.mark.parametrize("existing", [False, True])
def test_reset_rejects_task_link_change_after_preview(admin_client, create_linked_task, db, existing):
    data = _export(admin_client)
    guest_id, other_guest = db.scalars(select(Guest.id).order_by(Guest.id).limit(2))
    if existing:
        task = create_linked_task({"kind": "guest", "guest_id": guest_id})
    preview = _preview(admin_client, data).json()
    if existing:
        db.execute(update(Task).where(Task.id == task).values(source_guest_id=other_guest))
        db.commit()
        guest_id = other_guest
    else:
        task = create_linked_task({"kind": "guest", "guest_id": guest_id})

    response = _reset(admin_client, data, preview["fingerprint"])
    assert response.status_code == 409, response.text
    assert db.get(Task, task).source_guest_id == guest_id
    assert _backups() == []


def test_new_task_link_waits_for_fund_writer(create_linked_task, db, monkeypatch):
    from app.modules.tasks.application import sources

    guest_id = db.scalar(select(Guest.id).order_by(Guest.id).limit(1))
    pid_queue = SimpleQueue()
    validate = sources.validate_source

    def capture_pid(store, principal, source):
        pid_queue.put(store.db.scalar(select(func.pg_backend_pid())))
        return validate(store, principal, source)

    monkeypatch.setattr(sources, "validate_source", capture_pid)
    fr.lock_module(db)
    with ThreadPoolExecutor() as pool:
        request = pool.submit(create_linked_task, {"kind": "guest", "guest_id": guest_id})
        try:
            pid = pid_queue.get(timeout=10)
            waiting = text("SELECT EXISTS (SELECT FROM pg_locks WHERE pid = :pid "
                           "AND locktype = 'advisory' AND NOT granted)")
            deadline = monotonic() + 5
            while not db.scalar(waiting, {"pid": pid}):
                assert not request.done() and monotonic() < deadline, "Запись связи обошла замок фонда"
                sleep(0.02)
        finally:
            db.rollback()
        task_id = request.result(timeout=10)
    assert db.get(Task, task_id).source_guest_id == guest_id


def test_reset_keeps_vip_codes(admin_client, db):
    """Справочник VIP-кодов — настройка модуля: переживает «заменить всё» (как виды категорий),
    хотя гости и брони, ссылавшиеся на коды, удалены; в сырую копию он не входит."""
    from app.modules.guests.models import Guest, VipCode

    code = VipCode(code="9777", title="Остаётся", escorted=True, factor=1.5)
    db.add(code)
    db.flush()
    code_id = code.id
    db.scalar(select(Guest).limit(1)).vip_code_id = code_id
    db.commit()
    codes = _rows(db, VipCode)
    assert VipCode not in replacement.WIPE and VipCode in replacement.KEEP
    assert "guests_vip_codes" not in replacement.raw_sheet_names()
    try:
        data = _no_ids(_export(admin_client))
        r = _reset(admin_client, data, _preview(admin_client, data).json()["fingerprint"])
        assert r.status_code == 200, r.text
        db.expire_all()
        assert _rows(db, VipCode) == codes
        assert db.scalar(select(func.count()).select_from(Guest)) == 0
    finally:                                   # _restore вернёт гостей, а код снимаем после них
        db.rollback()
        db.close()
        from app.core.db import SessionLocal
        with SessionLocal() as s:
            s.execute(update(Guest).where(Guest.vip_code_id == code_id).values(vip_code_id=None))
            s.execute(VipCode.__table__.delete().where(VipCode.code == "9777"))
            s.commit()


def _other_tables(db) -> dict[str, int]:
    return {t: db.scalar(select(func.count()).select_from(Base.metadata.tables[t]))
            for t in Base.metadata.tables if not _stays_table(t) and t != "audit_log"}


def test_reset_keeps_employees_schedule_tabel_audit_and_module_settings(admin_client, db):
    """Удалены только данные шахматки: сотрудники, График, Табель, журнал и прочие таблицы
    приложения на месте; настройки модуля (метки, поля, сопровождение, надбавки и лимит) — тоже.
    Фонд — из файла исходной версией; брони и гости — пусто; шахматка открывается."""
    c = admin_client
    data = _no_ids(_export(c))
    parsed = fx.parse_fund(data)[0]
    others = _other_tables(db)
    assert others["employees"] and others["schedule_shifts"]
    keep = {m: _rows(db, m) for m in (StaysSettings, Label, CustomField, Escort)}
    assert keep[Label] and keep[Escort]
    audit_max = db.scalar(select(func.max(AuditLog.id)))
    audit_n = db.scalar(select(func.count()).select_from(AuditLog))
    fp = _preview(c, data).json()["fingerprint"]
    r = _reset(c, data, fp)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _other_tables(db) == others
    assert {m: _rows(db, m) for m in keep} == keep
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.id <= audit_max)) == audit_n
    after = _counts(db)
    assert {k: after[k] for k in ("reservations", "guests", "coverage", "ooo", "blocks")} == dict.fromkeys(
        ("reservations", "guests", "coverage", "ooo", "blocks"), 0)
    assert after["versions"] == 1
    assert r.json()["loaded"] == {"categories": len(parsed.categories), "groups": len(parsed.groups),
                                  "flags": len(parsed.flags), "units": len(parsed.units)}
    v = db.scalar(select(FundVersion))
    assert v.valid_from == INITIAL_DATE and v.status == "published"
    snap = c.get(f"{API}/fund/snapshot", params={"date": fr.local_date().isoformat()}).json()
    assert sorted(u["label"] for u in snap["units"]) == sorted(u.label for u in parsed.units)
    flagged = {u.label: u.flags for u in parsed.units}
    titles = {f["id"]: f["title"] for f in snap["flags"]}
    assert all({titles[f] for f in u["flags"]} == flagged[u["label"]] for u in snap["units"])
    today = fr.local_date().isoformat()
    board = c.get(f"{API}/board/units", params={"first": today, "last": today})
    assert board.status_code == 200 and board.json()["bars"] == []
    assert len(board.json()["units"]) == len(parsed.units)
    # файл без правок снова принимается — копия пригодна и для повторной загрузки
    assert _preview(c, _export(c)).json()["will_load"]["units"] == len(parsed.units)


@pytest.mark.parametrize("model,column,value", [
    (replacement.Guest, "note", "правка гостя после проверки"),
    (replacement.Reservation, "note", "правка брони после проверки"),
    (UnitState, "floor", "2026"),
])
def test_reset_rejects_in_place_edits_after_preview(admin_client, db, model, column, value):
    data = _export(admin_client)
    preview = _preview(admin_client, data)
    assert preview.status_code == 200, preview.text
    before = _counts(db)
    row = db.scalars(select(model).limit(1)).one()
    assert getattr(row, column) != value
    setattr(row, column, value)
    db.commit()

    r = _reset(admin_client, data, preview.json()["fingerprint"])

    assert r.status_code == 409, r.text
    assert "предпросмотр" in r.json()["detail"]
    assert _counts(db) == before and _backups() == []
    assert getattr(row, column) == value


def test_reset_rejects_preview_when_category_kind_is_archived(admin_client, db):
    data = _export(admin_client)
    preview = _preview(admin_client, data)
    assert preview.status_code == 200, preview.text
    parsed, errors = fx.parse_fund(data)
    assert not errors
    kind = db.scalars(select(replacement.CategoryKind).where(replacement.CategoryKind.title == parsed.categories[0].kind)).one()
    assert not kind.archived
    before = _counts(db)
    kind.archived = True
    db.commit()
    try:
        r = _reset(admin_client, data, preview.json()["fingerprint"])

        assert r.status_code == 409, r.text
        assert "предпросмотр" in r.json()["detail"]
        assert _counts(db) == before and _backups() == []
    finally:
        kind.archived = False
        db.commit()


def test_reset_rejects_another_valid_workbook_of_same_size(admin_client, db):
    data = _export(admin_client)
    replacement = _edit(data, lambda wb: wb[fx.SHEET_UNITS].cell(2, 2, "новый-объект"))
    reviewed = _preview(admin_client, data)
    alternate = _preview(admin_client, replacement)
    assert reviewed.status_code == alternate.status_code == 200, alternate.text
    assert reviewed.json()["will_load"] == alternate.json()["will_load"]
    before = _counts(db)

    r = _reset(admin_client, replacement, reviewed.json()["fingerprint"])

    assert r.status_code == 409, r.text
    assert "предпросмотр" in r.json()["detail"]
    assert _counts(db) == before and _backups() == []


def test_reset_rejects_changed_workbook_even_when_import_plan_is_identical(admin_client, db):
    data = _export(admin_client)
    replacement = _edit(data, lambda wb: setattr(wb.properties, "title", "Другая копия"))
    reviewed = _preview(admin_client, data)
    assert reviewed.status_code == 200, reviewed.text
    before = _counts(db)

    r = _reset(admin_client, replacement, reviewed.json()["fingerprint"])

    assert r.status_code == 409, r.text
    assert _counts(db) == before and _backups() == []


def test_reset_twice_second_conflicts(admin_client, db):
    """Повторное «Заменить всё» с отпечатком того же предпросмотра (вторая вкладка) — 409."""
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    assert _reset(c, data, fp).status_code == 200
    after = _counts(db)
    r = _reset(c, data, fp)
    assert r.status_code == 409 and "предпросмотр" in r.json()["detail"]
    assert _counts(db) == after
    assert len(_backups()) == 1


def test_reset_twice_same_size_second_conflicts(admin_client, db, monkeypatch):
    """Две вкладки с одним предпросмотром после загрузки того же файла: счётчики совпадают,
    но отпечаток строк — нет, вторая замена — 409. Часы сдвигаются на
    минуту за вызов: иначе три замены за секунду упёрлись бы в имя копии, а не в отпечаток."""
    import datetime as dt
    import itertools

    tick = itertools.count()
    start = fr.local_now()
    monkeypatch.setattr(fr, "local_now", lambda: start + dt.timedelta(minutes=next(tick)))
    c = admin_client
    data = _export(c)
    assert _reset(c, data, _preview(c, data).json()["fingerprint"]).status_code == 200
    fp = _preview(c, data).json()["fingerprint"]          # обе вкладки открыли предпросмотр
    assert _reset(c, data, fp).status_code == 200          # первая заменила тем же по размеру файлом
    after = _counts(db)
    assert after == json.loads(fp)["counts"]               # счётчики одни 409 не дали бы
    r = _reset(c, data, fp)
    assert r.status_code == 409 and "предпросмотр" in r.json()["detail"]
    assert _counts(db) == after and len(_backups()) == 2


def test_reset_backup_failure_deletes_nothing(admin_client, db, monkeypatch):
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    before = _counts(db)

    def broken(fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(backups.os, "fsync", broken)
    r = _reset(c, data, fp)
    assert r.status_code == 409
    assert "Не удалось сохранить копию — ничего не удалено" in r.json()["detail"]
    assert _backups() == []                                 # и без «.part»
    assert _counts(db) == before


def test_reset_failure_after_wipe_rolls_back(admin_client, db, monkeypatch):
    """Сбой после удаления (здесь — в загрузке фонда): транзакция откатывается, данные на месте;
    копия остаётся на диске — она безвредна."""
    c = admin_client
    data = _export(c)
    fp = _preview(c, data).json()["fingerprint"]
    before = _counts(db)

    def boom(*a, **k):
        raise RuntimeError("сбой загрузки")
    monkeypatch.setattr(fr.fund_drafts, "seed_initial", boom)
    with pytest.raises(RuntimeError, match="сбой загрузки"):
        _reset(c, data, fp)
    assert _counts(db) == before
    assert len(_backups()) == 1


def test_reset_ignores_ids_with_warning(admin_client, db):
    c = admin_client
    data = _export(c)
    p = _preview(c, data).json()
    assert p["warnings"] == ["ID в файле будут проигнорированы"]
    assert set(p["counts"]) == {"units", "categories", "groups", "flags", "versions", "reservations",
                                "guests", "coverage", "ooo", "blocks"}
    assert p["will_load"]["units"] == len(fx.parse_fund(data)[0].units)
    assert _preview(c, _no_ids(data)).json()["warnings"] == []
    old_max = db.scalar(select(func.max(UnitState.unit_id)))
    assert _reset(c, data, p["fingerprint"]).status_code == 200
    db.expire_all()
    ids = set(db.scalars(select(UnitState.unit_id)))
    assert ids and min(ids) > old_max           # id из файла не взяты: все объекты новые


def test_backup_download_rejects_path_traversal(admin_client, tmp_path):
    c = admin_client
    backups.BACKUP_DIR.mkdir(parents=True)
    (backups.BACKUP_DIR / "stays-20261028-120000.xlsx").write_bytes(b"ok")
    (backups.BACKUP_DIR / "stays-20261028-120000.xlsx.part").write_bytes(b"part")
    secret = tmp_path / "secret.xlsx"
    secret.write_bytes(b"secret")
    (backups.BACKUP_DIR / "stays-20261028-120001.xlsx").symlink_to(secret)
    assert c.get(f"{API}/fund/backups/stays-20261028-120000.xlsx").content == b"ok"
    for name in ("stays-20261028-120000.xlsx.part", "..%2Fsecret.xlsx", "%2e%2e%2fsecret.xlsx",
                 "stays-20261028-120001.xlsx", "stays-2026102-120000.xlsx",
                 "stays-20261028-120000.xlsx%00", "x%2Fstays-20261028-120000.xlsx",
                 "STAYS-20261028-120000.XLSX", "stays-20261028-120000.xlsx%2F..%2F..%2Fsecret.xlsx"):
        r = c.get(f"{API}/fund/backups/{name}")
        assert r.status_code == 404, (name, r.status_code)
        assert b"secret" not in r.content and b"part" not in r.content
    # «..» клиент схлопывает ещё до запроса — проверяем сам разбор имени
    for name in ("..", "../secret.xlsx", "/etc/passwd", "stays-20261028-120000.xlsx/..", "stays-20261028-120001.xlsx"):
        assert fr.backup_path(name) is None


def test_backup_sheets_header_width_equals_row_width(db, monkeypatch):
    """Листы «Брони» и «Гости» копии: столбцов в шапке ровно столько, сколько значений в строке."""
    seen: dict = {}
    real = fr._sheet

    def spy(title, head, rows):
        rows = [list(r) for r in rows]
        seen[title] = (head, rows)
        return real(title, head, rows)
    monkeypatch.setattr(fr, "_sheet", spy)
    fr.backup_bytes(db)
    for name in ("Брони", "Гости"):
        head, rows = seen[name]
        assert len(set(head)) == len(head), (name, head)
        assert rows, name
        assert {len(r) for r in rows} == {len(head)}, (name, len(head), {len(r) for r in rows})
