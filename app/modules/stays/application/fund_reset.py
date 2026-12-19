"""Начальная загрузка фонда — «заменить всё» (спецификация stays-fund-versions §9.3).

Переход с тестовых данных на реальные: все данные шахматки (фонд с версиями, брони, гости,
покрытие батлеров, OOO и блоки) удаляются, из файла фонда заводится исходная версия.
Только пока выключен переключатель «Шахматка в эксплуатации» (StaysSettings.in_production).
Перед удалением — полная копия данных модуля в Excel (§9.3; листы — Plan, Decision 4, плюс
по листу на каждую удаляемую таблицу). Настройки модуля
(KEEP) не трогаются. Сценарий fund_admin объединяет удаление, загрузку и аудит
в одной транзакции."""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterable
from decimal import Decimal
from hashlib import sha256
from typing import Any

from app.core.operation import Commit
from app.core.time import local_date, local_now
from app.modules.exchange.application.tables import Sheet, write_xlsx
from app.modules.fund.application import fund_drafts
from app.modules.fund.application.fund import FundConflict, FundError, draft_store
from app.modules.fund.application.fund_drafts import (
    _COLOR,
    _WEIGHT_MAX,
    FundFileError,
    _file_weight,
    unknown_kind_message,
)
from app.modules.fund.application.fund_versions import INITIAL_DATE, fund_on
from app.modules.fund.application.fund_xlsx import (
    PATH_SEP,
    SHEET_CATEGORIES,
    SHEET_FLAGS,
    SHEET_TREE,
    SHEET_UNITS,
    FileError,
    ParsedFund,
    fund_sheets,
)
from app.modules.fund.application.locking import lock_module
from app.modules.fund.ports.drafts import KindRow
from app.modules.guests.application.guests import guest_dictionaries
from app.modules.guests.ports.profiles import Guest

from ..ports.backups import BackupExists, Backups
from . import allocation
from .context import allocation_store, booking_resources, catalog_store
from .replacement_access import replacement
from .stays_catalog import get_settings

CONFIRM_WORD = "ЗАМЕНИТЬ"
IDS_IGNORED = "ID в файле будут проигнорированы"
SHEET_RESERVATIONS = "Брони"
SHEET_GUESTS = "Гости"
SHEET_TASK_LINKS = "Связи задач"

type TaskLinks = Iterable[tuple[int, int | None, int | None]]
_task_links_provider: Callable[[Commit], TaskLinks] | None = None


def set_task_links_provider(provider: Callable[[Commit], TaskLinks]) -> None:
    """Подключить чтение связей из модуля задач при сборке приложения."""
    global _task_links_provider
    _task_links_provider = provider


def _task_links(db: Commit) -> TaskLinks:
    if _task_links_provider is None:
        raise RuntimeError("Чтение связей задач не подключено")
    return _task_links_provider(db)


_backups: Backups


def set_backups(backups: Backups) -> None:
    global _backups
    _backups = backups


def reset_counts(db: Commit) -> dict[str, int]:
    return replacement(db).counts()


def reset_state(db: Commit) -> dict:
    """Отпечаток удаляемых строк и связей, а также справочника для плана загрузки."""
    digest = sha256()
    for row in replacement(db).fingerprint_rows():
        digest.update(_canonical_json(row) + b"\n")


    digest.update(b"task_links\n")
    detached_tasks = 0
    for link in _task_links(db):
        digest.update(_canonical_json(link) + b"\n")
        detached_tasks += 1
    return {"counts": reset_counts(db), "data_sha256": digest.hexdigest(), "detached_tasks": detached_tasks}


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def fingerprint(state: dict) -> str:
    return _canonical_json(state).decode("utf-8")


def _confirmation_state(state: dict, workbook_sha256: str, plan: dict) -> dict:
    review = sha256(_canonical_json([state, workbook_sha256, plan]))
    return {"counts": state["counts"], "workbook_sha256": workbook_sha256, "review_sha256": review.hexdigest()}


def parse_fingerprint(s: str) -> dict:
    try:
        v = json.loads(s)
    except ValueError:
        v = None
    if not isinstance(v, dict):
        raise FundError("Нет отпечатка предпросмотра — выполните предпросмотр заново")
    return v


# ── файл → данные исходной версии ──────────────────────────────────────────


def plan_load(parsed: ParsedFund, kinds: list[KindRow]) -> tuple[dict, list[FileError]]:
    """Разобранный файл → аргументы fund_drafts.seed_initial. ID и «Из чего» игнорируются.
    seed_initial не проверяет входные данные (демо-сид), поэтому всё, что упало бы на
    KeyError или ограничении БД, — здесь ошибкой файла с листом и строкой."""
    errors: list[FileError] = []

    def err(sheet: str, row: int, msg: str) -> None:
        errors.append(FileError(sheet, row, msg))

    def dup(sheet: str, seen: dict, key, row: int, what: str) -> bool:
        if key in seen:
            err(sheet, row, f"{what} повторяется (первый раз в строке {seen[key]})")
            return True
        seen[key] = row
        return False

    by_title = {k.title.casefold(): k.id for k in kinds if not k.archived}
    cats: list[dict] = []
    codes: dict[str, int] = {}
    for c in parsed.categories:
        if not c.code or not c.title:
            err(SHEET_CATEGORIES, c.row_no, "не указан код или название категории")
        dup(SHEET_CATEGORIES, codes, c.code, c.row_no, f"код «{c.code}»")
        if len(c.code) > 16:
            err(SHEET_CATEGORIES, c.row_no, "код категории длиннее 16 символов")
        if len(c.title) > 120:
            err(SHEET_CATEGORIES, c.row_no, "название категории длиннее 120 символов")
        kind = by_title.get(c.kind.strip().casefold())
        if not c.kind.strip():
            err(SHEET_CATEGORIES, c.row_no, "не указан вид категории")
        elif kind is None:
            err(SHEET_CATEGORIES, c.row_no, unknown_kind_message(c.kind, kinds))
        weight = _file_weight(c.weight)
        if weight is None:
            err(SHEET_CATEGORIES, c.row_no, f"вес {c.weight} — ожидается число больше 0 и не больше {_WEIGHT_MAX}")
        cats.append({"code": c.code, "title": c.title, "kind_id": kind, "escorted": c.escorted,
                     "weight": weight, "sort_order": c.sort_order})

    groups: list[dict] = []
    paths: dict[tuple[str, ...], int] = {}
    for g in sorted(parsed.groups, key=lambda g: len(g.path)):          # родитель раньше потомка
        if not g.path or any(not p or "/" in p for p in g.path):
            err(SHEET_TREE, g.row_no, "путь узла пуст, содержит пустое звено или «/» в названии")
            continue
        if dup(SHEET_TREE, paths, g.path, g.row_no, f"путь «{PATH_SEP.join(g.path)}»"):
            continue
        if len(g.path[-1]) > 120:
            err(SHEET_TREE, g.row_no, "название узла длиннее 120 символов")
        if len(g.path) > 1 and g.path[:-1] not in paths:
            err(SHEET_TREE, g.row_no, f"нет родителя «{PATH_SEP.join(g.path[:-1])}»")
        groups.append({"path": list(g.path), "sort_order": g.sort_order, "escorted": g.escorted})

    flags: list[dict] = []
    titles: dict[str, int] = {}
    for i, f in enumerate(parsed.flags):
        sheet, row = (SHEET_FLAGS, f.row_no) if f.row_no else (SHEET_UNITS, 1)
        if not f.title or dup(sheet, titles, f.title, row, f"флаг «{f.title}»"):
            continue
        if len(f.title) > 80:
            err(sheet, row, f"название флага «{f.title[:20]}…» длиннее 80 символов")
        if f.color and not _COLOR.fullmatch(f.color):
            err(sheet, row, f"цвет «{f.color}» — ожидается #RRGGBB")
        flags.append({"title": f.title, "sort_order": i * 10, **({"color": f.color} if f.color else {})})

    units: list[dict] = []
    labels: dict[str, int] = {}
    for u in parsed.units:
        if not u.label:
            err(SHEET_UNITS, u.row_no, "не указан номер объекта")
        dup(SHEET_UNITS, labels, u.label, u.row_no, f"номер «{u.label}»")
        if len(u.label) > 40:
            err(SHEET_UNITS, u.row_no, "номер объекта длиннее 40 символов")
        if len(u.floor) > 8:
            err(SHEET_UNITS, u.row_no, "этаж длиннее 8 символов")
        if u.category_code not in codes:
            err(SHEET_UNITS, u.row_no, f"неизвестная категория «{u.category_code}»")
        if u.group_path is not None and tuple(u.group_path) not in paths:
            err(SHEET_UNITS, u.row_no, f"неизвестный узел «{PATH_SEP.join(u.group_path)}»")
        for t in sorted(u.flags):
            if t not in titles:
                err(SHEET_UNITS, u.row_no, f"неизвестный флаг «{t}»")
        units.append({"label": u.label, "category": u.category_code,
                      "path": list(u.group_path) if u.group_path else None,
                      "floor": u.floor, "flags": sorted(u.flags)})
        if u.detail_fields:
            units[-1].update(area=u.area, bedrooms=u.bedrooms, capacity=u.capacity, linked_label=u.linked_label)
    return {"categories": cats, "groups": groups, "flags": flags, "units": units}, errors


def _replacement_plan(db: Commit, parsed: ParsedFund) -> tuple[dict, list[FileError]]:
    """Сохраняем группы по названию флага. ID в файле при полной замене игнорируются."""
    plan, errors = plan_load(parsed, replacement(db).kinds())
    store = draft_store(db)
    flags = {f.title: f for f in store.flags()}
    for flag in plan["flags"]:
        if existing := flags.get(flag["title"]):
            flag["group_id"] = existing.group_id
    rules = fund_drafts.flag_rules(store)
    for unit in parsed.units:
        selected = {flags[t].id for t in unit.flags if t in flags}
        for rule in rules:
            if message := rule.violation(selected):
                errors.append(FileError(SHEET_UNITS, unit.row_no, message))
    return plan, errors


def _will_load(plan: dict) -> dict[str, int]:
    return {k: len(v) for k, v in plan.items()}


def _warnings(parsed: ParsedFund) -> list[str]:
    rows: list[Any] = [*parsed.categories, *parsed.groups, *parsed.flags, *parsed.units]
    if any(r.id is not None for r in rows) or any(u.predecessors for u in parsed.units):
        return [IDS_IGNORED]
    return []


def _not_in_production(db: Commit) -> None:
    if get_settings(catalog_store(db)).in_production:
        raise FundConflict("Шахматка в эксплуатации — начальная загрузка недоступна")


def preview(db: Commit, parsed: ParsedFund, workbook: bytes) -> dict:
    """Что удалит и загрузит начальная загрузка; fingerprint — для подтверждения."""
    lock_module(db)
    _not_in_production(db)
    plan, errors = _replacement_plan(db, parsed)
    if errors:
        raise FundFileError(errors)
    state = reset_state(db)
    return {"counts": state["counts"], "will_load": _will_load(plan), "warnings": _warnings(parsed),
            "detached_tasks": state["detached_tasks"],
            "fingerprint": fingerprint(_confirmation_state(state, sha256(workbook).hexdigest(), plan))}


# ── копия ──────────────────────────────────────────────────────────────────


def _sheet(title: str, head: list[str], rows) -> Sheet:
    return Sheet(title, header=head, rows=list(rows), freeze="A2")


def _guest_name(g: Guest) -> str:
    return " ".join(x for x in (g.last_name, g.first_name, g.middle_name) if x)


def backup_bytes(db: Commit) -> bytes:
    """Копия данных модуля: фонд на сегодня листами файла фонда (их же принимает загрузка),
    брони и гости — листами «Брони», «Гости». Лист «Связи задач» содержит прежние привязки.
    Затем по листу на каждую таблицу WIPE со всеми удаляемыми строками."""
    sheets = fund_sheets(fund_on(db, local_date()), draft_store(db).flags())
    store = replacement(db)
    code = store.codes()
    label = store.units()
    labels = store.labels()
    guests = store.profiles()


    units: dict[int, list[str]] = {}
    for rid, uid in store.assignments():

        if uid is not None:
            units.setdefault(rid, [])
            if (lb := label.get(uid, f"#{uid}")) not in units[rid]:
                units[rid].append(lb)
    occ: dict[int, list[str]] = {}
    for rid, gid, role in store.occupants():

        name = _guest_name(guests[gid]) if gid in guests else f"#{gid}"
        occ.setdefault(rid, []).append(f"{name} (главный)" if role == "main" else name)
    yn = {True: "да", False: ""}
    vip = guest_dictionaries(db).code_texts()
    sheets.append(_sheet(SHEET_RESERVATIONS,
           ["ID", "номер", "статус", "заезд", "выезд", "РЗ", "ПВ", "категория (код)", "объекты", "гости",
            "метка", "заказчик", "оплата за (код)", "примечание", "код", "сопровождение", "система", "экземпляр", "внешний ID",
            "поля"],
           ([r.id, r.number, r.status, r.check_in, r.check_out, yn[bool(r.early)], yn[bool(r.late)],
             code.get(r.category_id, f"#{r.category_id}"), ", ".join(units.get(r.id, [])),
             "; ".join(occ.get(r.id, [])), labels.get(r.label_id or 0, ""), r.customer, code.get(r.paid_category_id or r.category_id, ""),
             r.note, vip.get(r.vip_code_id or 0, ("", False))[0], r.escort_mode, r.ext_system, r.ext_instance, r.ext_id or "", _raw(r.fields)]
            for r in store.bookings())))
    sheets.append(_sheet(SHEET_GUESTS,
           ["ID", "фамилия", "имя", "отчество", "телефон", "email", "дата рождения", "особый", "код",
            "предпочтения", "особые даты", "поля", "примечание", "система", "экземпляр", "внешний ID"],
           ([g.id, g.last_name, g.first_name, g.middle_name, g.phone, g.email, g.birth_date, yn[bool(g.special)], vip.get(g.vip_code_id or 0, ("", False))[0],
             _raw(g.preferences), _raw(g.special_dates), _raw(g.fields), g.note, g.ext_system, g.ext_instance, g.ext_id or ""]
            for g in guests.values())))
    sheets.append(_sheet(SHEET_TASK_LINKS, ["ID задачи", "ID гостя", "ID брони"], _task_links(db)))
    sheets += _raw_sheets(db)
    return write_xlsx(sheets)


def _raw(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dt.date | dt.datetime):
        return v.isoformat()
    if isinstance(v, dict | list):
        return json.dumps(v, ensure_ascii=False)
    return v


def _raw_sheets(db: Commit) -> list[Sheet]:
    """По листу на каждую удаляемую таблицу (WIPE): заголовок — колонки, строка — запись БД.
    Человекочитаемые листы выше — для просмотра; эти — полная копия всего, что удаляется
    (будущие версии и черновик фонда, блоки и OOO, покрытие, переезды, логистика…)."""
    return [_sheet(name, cols, ([_raw(v) for v in row] for row in rows))
            for name, cols, rows in replacement(db).raw_tables()]


class BackupError(FundConflict):
    """Копию записать не удалось (диск, права): замена не начиналась."""


def backup_module(db: Commit) -> str:
    """До удаления данных получить имя полностью сохранённой копии."""
    data = backup_bytes(db)
    try:
        return _backups.save(local_now(), data)
    except BackupExists as e:
        raise FundConflict("Копия с таким временем уже есть — повторите через секунду") from e
    except OSError as e:
        raise BackupError(f"Не удалось сохранить копию — ничего не удалено ({e.strerror or e})") from e


def backup_path(name: str) -> str | None:
    return _backups.path(name)


# ── замена ─────────────────────────────────────────────────────────────────


def wipe(db: Commit) -> None:
    """Удаляет данные шахматки (WIPE) в порядке внешних ключей; KEEP не трогает."""
    replacement(db).wipe()


def initial_load(db: Commit, parsed: ParsedFund, principal, expected_state: dict, *,
                 confirm: str, workbook: bytes, filename: str = "") -> dict:
    """«Начальная загрузка (заменить всё)». Под замком модуля: 409 — в эксплуатации или
    данные, файл либо план изменились после предпросмотра; 422 — нет слова подтверждения
    или ошибка в файле. Затем копия, удаление, загрузка исходной версии и аудит stays_reset."""
    lock_module(db)
    _not_in_production(db)
    if confirm != CONFIRM_WORD:
        raise FundError(f"Для замены введите слово «{CONFIRM_WORD}»")
    workbook_sha256 = sha256(workbook).hexdigest()
    plan, errors = _replacement_plan(db, parsed)
    if errors:
        if expected_state.get("workbook_sha256") == workbook_sha256:
            # Тот же файл успешно прошёл проверку, но план больше не применим.
            raise FundConflict("План загрузки изменился после предпросмотра — повторите предпросмотр")
        raise FundFileError(errors)
    state = reset_state(db)
    if _confirmation_state(state, workbook_sha256, plan) != expected_state:
        raise FundConflict("Данные шахматки, файл или план изменились после предпросмотра — повторите предпросмотр")
    counts = state["counts"]
    backup_name = backup_module(db)
    store = replacement(db)
    maxima = store.maxima()
    wipe(db)
    held = store.hold(maxima)


    now = local_now()
    store.publish(INITIAL_DATE, principal.user.id if principal else None, now)


    fund_drafts.seed_initial(draft_store(db), **plan)
    store.release(held)
    allocation.run_allocation(allocation_store(db))
    loaded = _will_load(plan)
    result = {"deleted": counts, "loaded": loaded, "backup": backup_name, "detached_tasks": state["detached_tasks"]}
    booking_resources(db).store.audit(principal, "stays_reset", "stays", {**result, "filename": filename})
    return result


def set_in_production(db: Commit, principal, value: bool) -> bool:
    lock_module(db)
    row = get_settings(catalog_store(db))
    before = bool(row.in_production)
    row.in_production = value
    draft_store(db).flush()
    booking_resources(db).store.audit(principal, "stays_in_production", "stays_settings:in_production", {"from": before, "to": value})
    return value
