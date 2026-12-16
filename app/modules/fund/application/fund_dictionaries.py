"""Справочники флагов объектов и видов категорий: вне черновика, меняются сразу (§3, §4).

Справочники не версионируются, поэтому правка действует без публикации. Роутер проверяет
право ``stays.setup``.
"""
from __future__ import annotations

from app.core.principal import Principal

from ..ports.drafts import DraftStore
from . import fund_drafts as fd
from .fund_forms import FlagIn, KindIn


def _done(db: DraftStore, principal: Principal, target: str, payload: dict, row_id: int) -> dict:
    db.audit(principal, "stays_fund", target, payload)
    return {"id": row_id}


def save_flag(db: DraftStore, principal: Principal, payload: FlagIn, flag_id: int | None) -> dict:
    with db.transaction():
        fid = fd.save_flag(db, payload.model_dump(), flag_id)
        return _done(db, principal, f"flag:{fid}", payload.model_dump(), fid)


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
