"""Справочники флагов объектов и видов категорий: вне черновика, меняются сразу (§3, §4).

Справочники не версионируются, поэтому правка действует без публикации. Роутер проверяет
право ``stays.setup``.
"""
from __future__ import annotations

from app.core.principal import Principal

from ..ports.drafts import DraftStore, FlagGroupRow
from . import fund_drafts as fd
from .fund import FundConflict, FundError
from .fund_forms import FlagGroupIn, FlagIn, KindIn


def _done(db: DraftStore, principal: Principal, target: str, payload: dict, row_id: int) -> dict:
    db.audit(principal, "stays_fund", target, payload)
    return {"id": row_id}


def _group(db: DraftStore, gid: int) -> FlagGroupRow:
    row = next((g for g in db.flag_groups() if g.id == gid), None)
    if row is None:
        raise FundError("Группы особенностей нет в справочнике")
    return row


def save_flag_group(db: DraftStore, principal: Principal, payload: FlagGroupIn, gid: int | None) -> dict:
    with db.transaction():
        db.lock()
        if any(g.id != gid and g.title.casefold() == payload.title.casefold() for g in db.flag_groups()):
            raise FundConflict(f"Группа «{payload.title}» уже есть")
        row = db.new_flag_group() if gid is None else _group(db, gid)
        row.title, row.sort_order = payload.title, payload.sort_order
        row.multiple, row.required = payload.multiple, payload.required
        row.show, row.symbol, row.color = payload.show, payload.symbol, payload.color
        db.flush()
        return _done(db, principal, f"flag_group:{row.id}", payload.model_dump(), row.id)


def delete_flag_group(db: DraftStore, principal: Principal, gid: int) -> dict:
    with db.transaction():
        db.lock()
        row = _group(db, gid)
        if any(f.group_id == gid for f in db.flags()):
            raise FundConflict("Сначала перенесите особенности из группы, включая архивные")
        db.delete_flag_group(row)
        return _done(db, principal, f"flag_group:{gid}", {"delete": True}, gid)


def save_flag(db: DraftStore, principal: Principal, payload: FlagIn, flag_id: int | None) -> dict:
    with db.transaction():
        data = payload.model_dump(exclude_unset=True)
        fid = fd.save_flag(db, data, flag_id)
        return _done(db, principal, f"flag:{fid}", data, fid)


def archive_flag(db: DraftStore, principal: Principal, flag_id: int, archived: bool) -> dict:
    with db.transaction():
        fd.archive_flag(db, flag_id, archived)
        return _done(db, principal, f"flag:{flag_id}", {"archived": archived}, flag_id)


def delete_flag(db: DraftStore, principal: Principal, flag_id: int) -> dict:
    with db.transaction():
        fd.delete_flag(db, flag_id)
        return _done(db, principal, f"flag:{flag_id}", {"delete": True}, flag_id)


def save_kind(db: DraftStore, principal: Principal, payload: KindIn, kind_id: int | None) -> dict:
    with db.transaction():
        kid = fd.save_kind(db, payload.model_dump(), kind_id)
        return _done(db, principal, f"kind:{kid}", payload.model_dump(), kid)


def archive_kind(db: DraftStore, principal: Principal, kind_id: int, archived: bool) -> dict:
    with db.transaction():
        fd.archive_kind(db, kind_id, archived)
        return _done(db, principal, f"kind:{kind_id}", {"archived": archived}, kind_id)


def delete_kind(db: DraftStore, principal: Principal, kind_id: int) -> dict:
    with db.transaction():
        fd.delete_kind(db, kind_id)
        return _done(db, principal, f"kind:{kind_id}", {"delete": True}, kind_id)
