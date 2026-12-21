"""Запись черновика фонда и версий: операции со сверкой ревизии, журналом и предпросмотром (§4, §9.2).

Каждая запись черновика несёт ``draft_id`` и ``rev`` (оптимистичная блокировка: 409 при расхождении) и
возвращает новый ``rev``. Публикация и удаление версии — операции с предпросмотром: разница
по броням показывается до сохранения. Роутер проверяет право ``stays.setup``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict

from pydantic import BaseModel

from app.core.principal import Principal

from ..ports.drafts import DraftStore
from . import fund_drafts as fd
from . import fund_xlsx as fx
from .fund import StaleFundPreview
from .fund_forms import (
    DraftCategoryIn,
    DraftGroupIn,
    DraftIn,
    DraftMoveIn,
    DraftUnitIn,
    FlagValueIn,
    MergeIn,
    SplitIn,
)


def _done(db: DraftStore, principal: Principal, target: str, payload: dict, **extra) -> dict:
    """Журнал; ответ — новый rev черновика и результат действия."""
    draft = fd.current_draft(db)
    db.audit(principal, "stays_fund_version", target, payload)
    return {"rev": draft.rev if draft else None, **extra}


def _data(payload: BaseModel) -> dict:
    return payload.model_dump(exclude={"draft_id", "rev"}, exclude_unset=True)


def open_draft(db: DraftStore, principal: Principal, payload: DraftIn) -> dict:
    with db.transaction():
        d = fd.open_draft(db, payload.valid_from, principal.user.id, payload.note)
        return _done(db, principal, f"fund_draft:{d.id}", {"open": payload.valid_from.isoformat()},
                     id=d.id, valid_from=d.valid_from.isoformat())


def move_draft(db: DraftStore, principal: Principal, payload: DraftMoveIn) -> dict:
    with db.transaction():
        fd.move_draft_date(db, payload.draft_id, payload.rev, payload.valid_from)
        return _done(db, principal, "fund_draft", {"move": payload.valid_from.isoformat()},
                     valid_from=payload.valid_from.isoformat())


def save_category(db: DraftStore, principal: Principal, payload: DraftCategoryIn, category_id: int | None) -> dict:
    with db.transaction():
        cid = fd.save_category(db, payload.draft_id, payload.rev, _data(payload), category_id)
        return _done(db, principal, f"fund_draft:category:{cid}", {"save": _data(payload)}, id=cid)


def retire_category(db: DraftStore, principal: Principal, draft_id: int, rev: int, category_id: int) -> dict:
    with db.transaction():
        fd.retire_category(db, draft_id, rev, category_id)
        return _done(db, principal, f"fund_draft:category:{category_id}", {"retire": True})


def save_group(db: DraftStore, principal: Principal, payload: DraftGroupIn, group_id: int | None) -> dict:
    with db.transaction():
        gid = fd.save_group(db, payload.draft_id, payload.rev, _data(payload), group_id)
        return _done(db, principal, f"fund_draft:group:{gid}", {"save": _data(payload)}, id=gid)


def retire_group(db: DraftStore, principal: Principal, draft_id: int, rev: int, group_id: int) -> dict:
    with db.transaction():
        fd.retire_group(db, draft_id, rev, group_id)
        return _done(db, principal, f"fund_draft:group:{group_id}", {"retire": True})


def save_unit(db: DraftStore, principal: Principal, payload: DraftUnitIn, unit_id: int | None) -> dict:
    with db.transaction():
        uid = fd.save_unit(db, payload.draft_id, payload.rev, _data(payload), unit_id)
        return _done(db, principal, f"fund_draft:unit:{uid}", {"save": _data(payload)}, id=uid)


def retire_unit(db: DraftStore, principal: Principal, draft_id: int, rev: int, unit_id: int) -> dict:
    with db.transaction():
        fd.retire_unit(db, draft_id, rev, unit_id)
        return _done(db, principal, f"fund_draft:unit:{unit_id}", {"retire": True})


def merge_units(db: DraftStore, principal: Principal, payload: MergeIn) -> dict:
    with db.transaction():
        data = payload.model_dump(exclude={"draft_id", "rev", "unit_ids"}, exclude_unset=True)
        new_id = fd.merge_units(db, payload.draft_id, payload.rev, payload.unit_ids, data)
        return _done(db, principal, f"fund_draft:unit:{new_id}",
                     {"merge": payload.unit_ids, "into": data}, id=new_id)


def split_unit(db: DraftStore, principal: Principal, unit_id: int, payload: SplitIn) -> dict:
    with db.transaction():
        parts = [p.model_dump(exclude_unset=True) for p in payload.parts]
        ids = fd.split_unit(db, payload.draft_id, payload.rev, unit_id, parts)
        return _done(db, principal, f"fund_draft:unit:{unit_id}", {"split": parts, "into": ids}, ids=ids)


def set_flags(db: DraftStore, principal: Principal, payload: FlagValueIn) -> dict:
    with db.transaction():
        fd.set_flag(db, payload.draft_id, payload.rev, payload.flag_id, payload.unit_ids, payload.value)
        return _done(db, principal, f"fund_draft:flag:{payload.flag_id}",
                     {"units": payload.unit_ids, "value": payload.value})


def _parse_file(db: DraftStore, version_id: int, data: bytes) -> fx.ParsedFund:
    parsed, errors = fx.parse_fund(data, known_unit_ids=set(db.snapshot(version_id).units))
    if parsed is None:
        raise fd.FundFileError(errors)
    return parsed


def _preview_token(db: DraftStore, base_id: int, valid_from: dt.date, data: bytes) -> str:
    """Отпечаток исходных данных импорта. Порядок строк в выборках не влияет на результат."""
    fund = db.load_fund(base_id)
    state = {
        "date": valid_from.isoformat(),
        "base": base_id,
        "rows": fund.rows,
        "assignments": {uid: sorted(flags) for uid, flags in fund.flags.items()},
        "flags": sorted((f.id, f.title, f.color, f.archived, f.group_id) for f in db.flags()),
        "kinds": sorted((k.id, k.title, k.archived) for k in db.kinds()),
    }
    digest = hashlib.sha256(data)
    digest.update(json.dumps(state, sort_keys=True, default=str).encode())
    return digest.hexdigest()


def preview_import(db: DraftStore, valid_from: dt.date, data: bytes) -> dict[str, str | dict[str, dict[str, int]]]:
    with db.transaction():
        db.lock()
        base = fd.draft_base(db, valid_from)
        counts = fd.file_counts(db, base.id, _parse_file(db, base.id, data))
        return {"counts": counts, "preview_token": _preview_token(db, base.id, valid_from, data)}


def import_file(db: DraftStore, principal: Principal, valid_from: dt.date, filename: str | None,
                data: bytes, preview_token: str | None = None) -> dict:
    """«Загрузить как черновик с даты» (§9.3): открывает черновик на ``valid_from`` (409, если
    он уже есть) и применяет к нему файл. Ошибки файла — ``FundFileError`` (422 со списком), и
    тогда не остаётся ничего, даже черновика: всё — одна транзакция. ``flags`` — правки
    справочника флагов {created, renamed, recoloured}: справочник не версионируется."""
    with db.transaction():
        if preview_token is not None:
            db.lock()
            base = fd.draft_base(db, valid_from)
            if preview_token != _preview_token(db, base.id, valid_from, data):
                raise StaleFundPreview("Файл, дата или фонд изменились. Повторите проверку Excel.")
        draft = fd.open_draft(db, valid_from, principal.user.id)
        parsed = _parse_file(db, draft.id, data)
        result, flags = fd.apply_file(db, draft.id, draft.rev, parsed)
        change = asdict(result)
        names = {"unit": "label", "category": "code", "group": "title"}
        retired = [{"entity": entity, "id": e["id"], "name": e["before"].get(names[entity])}
                   for entity, key in (("unit", "units"), ("group", "groups"), ("category", "categories"))
                   for e in change[key] if e["kind"] == "retired"]
        counts = {key: {k: sum(e["kind"] == k for e in change[key]) for k in ("added", "changed", "retired")}
                  for key in ("units", "categories", "groups")}
        db.audit(principal, "stays_fund_import", f"fund_draft:{draft.id}",
              {"valid_from": valid_from.isoformat(), "filename": filename, "counts": counts,
               "flags": flags, "units_flags_changed": len(change["flags"])})
        return {"id": draft.id, "valid_from": draft.valid_from.isoformat(), "rev": draft.rev,
                "diff": change, "retired": retired, "flags": flags}
