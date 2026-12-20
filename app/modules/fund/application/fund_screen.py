"""Чтение версий фонда: снимок на дату, список версий, разница черновика, файл фонда (§4, §9.1).

Чтение — тем, кто видит шахматку; запись черновика — ``fund_draft_edit.py``.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict

from app.core.errors import Conflict, NotFound, Validation
from app.core.time import local_iso

from ..domain.snapshots import FundDiff, FundSnapshot, compare
from ..ports.read import FundReader, Version
from . import fund_xlsx as fx
from .timeline import snapshot_on


def fund_at(reader: FundReader, date: dt.date) -> FundSnapshot:
    """Фонд на дату. Дата раньше первой версии — ошибка ввода (422)."""
    try:
        return snapshot_on(reader, date)
    except LookupError as e:
        raise Validation(str(e)) from e


def _version_dict(v: Version) -> dict:
    return {"id": v.id, "valid_from": v.valid_from.isoformat(), "status": v.status, "rev": v.rev}


def _snapshot_dict(reader: FundReader, version: Version, snap: FundSnapshot) -> dict:
    return {
        "version": _version_dict(version),
        "categories": [{"id": c.id, "code": c.code, "title": c.title, "kind_id": c.kind_id, "weight": c.weight,
                        "escorted": c.escorted, "sort_order": c.sort_order}
                       for c in sorted(snap.categories.values(), key=lambda c: (c.sort_order, c.id))],
        "groups": [{"id": g.id, "parent_id": g.parent_id, "title": g.title, "sort_order": g.sort_order,
                    "escorted": g.escorted, "path": list(g.path)}
                   for g in sorted(snap.groups.values(), key=lambda g: (g.sort_order, g.id))],
        "units": [{"id": u.id, "label": u.label, "category_id": u.category_id, "group_id": u.group_id,
                   "floor": u.floor, "flags": sorted(u.flags), "area": u.area, "bedrooms": u.bedrooms,
                   "capacity": u.capacity, "linked_unit_id": u.linked_unit_id,
                   "path": list(snap.groups[u.group_id].path) if u.group_id in snap.groups else []}
                  for u in sorted(snap.units.values(), key=lambda u: (u.label, u.id))],
        "flag_groups": [asdict(g) for g in reader.flag_groups()],
        "flags": [{"id": f.id, "group_id": f.group_id, "title": f.title, "color": f.color, "sort_order": f.sort_order,
                   "archived": f.archived}
                  for f in reader.flags()],
        "kinds": [asdict(k) for k in reader.kinds()],
    }


def snapshot(reader: FundReader, date: dt.date | None, version_id: int | None) -> dict:
    """Фонд на дату или версия по номеру — ровно одно из двух."""
    if (date is None) == (version_id is None):
        raise Validation("Укажите ровно один параметр: date или version_id")
    if version_id is not None:
        version = reader.version(version_id)
        if version is None:
            raise NotFound("Версии фонда нет")
        snap = reader.snapshot(version_id)
    else:
        assert date is not None         # ровно один из параметров — проверено выше
        snap = fund_at(reader, date)
        version = reader.version(snap.version_id)
        if version is None:
            raise NotFound("Версии фонда нет")
    return _snapshot_dict(reader, version, snap)


def versions(reader: FundReader) -> list[dict]:
    return [{"id": v.id, "valid_from": v.valid_from.isoformat(), "status": v.status, "author": name,
             "note": v.note, "published_at": local_iso(v.published_at, "auto")}
            for v, name in reader.versions()]


def draft_diff(reader: FundReader) -> dict:
    """Что изменено в черновике против его базы."""
    draft = reader.draft()
    if draft is None:
        raise Conflict("Черновика фонда нет")
    if draft.base_version_id is None:
        return asdict(FundDiff())
    base = reader.snapshot(draft.base_version_id)
    mine = reader.snapshot(draft.id)
    out = asdict(compare(base, mine))
    # «новый · из 12134» (§10): у нового объекта — обозначения тех, из кого он получился
    # (деление, объединение в этом черновике); выведенный предшественник — по базе черновика
    preds: dict[int, list[int]] = {}
    for unit_id, pred in reader.predecessors(draft.id):
        preds.setdefault(unit_id, []).append(pred)
    if preds:
        name = {i: u.label for i, u in {**base.units, **mine.units}.items()}
        for e in out["units"]:
            if e["kind"] == "added":
                e["from"] = [name.get(p, f"#{p}") for p in sorted(preds.get(e["id"], []))]
    return out


def export_file(reader: FundReader, date: dt.date) -> tuple[bytes, str]:
    """Фонд на дату файлом Excel — он же образец для загрузки (§9.1): содержимое и имя файла."""
    data = fx.export_fund(fund_at(reader, date), reader.flags())
    return data, f"fund-{date.isoformat()}.xlsx"
