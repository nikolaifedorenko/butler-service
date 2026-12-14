"""Сверки справочника ночного обхода для экрана «Настройки → Обзор»."""
from __future__ import annotations

from ..ports.dictionaries import OverviewReader


def overview_checks(db: OverviewReader) -> list[dict]:
    """Зоны, у которых есть объекты, но шаблон чек-листа пуст."""
    out: list[dict] = []
    zones = db.active_zones()
    if not zones:
        return out
    areas_by_zone = db.areas_by_zone()
    with_items = db.zones_with_items()
    for zid, zname in sorted(zones.items(), key=lambda kv: kv[1]):
        if areas_by_zone.get(zid) and zid not in with_items:
            out.append({"code": "APP-NIGHT-ZONE-NO-TEMPLATE", "level": "warn", "screen": "night",
                        "text": (f"Зона «{zname}»: в шаблоне чек-листа нет активных пунктов — "
                                 f"объекты зоны ({areas_by_zone[zid]}) проверяются только по "
                                 f"индивидуальным пунктам. Задайте шаблон в «Настройки → Ночной обход»")})
    return out
