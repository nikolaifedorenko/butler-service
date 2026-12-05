"""Правила объединения дублей гостей (addendum §3): план переноса связей «кто кому» и слияние
значений профиля. Чистые функции над кортежами и словарями — загрузка и запись в application.

Значения оставляемого (keep) побеждают; недостающее берётся у дубля (drop). Семейные связи
проверяются по графу семьи тем же кодом, что и добавление связи; нарушение — MergeConflict,
прикладной слой переводит его в конфликт 409 с пояснением для формы.
"""
from __future__ import annotations

from typing import Any

from .family_tree import FamilyRelation, build_graph
from .kinship import check_parent, check_spouse

# связь дубля: (id, a, b, kind, former); решение: (id связи, итог, новая a, новая b, id связи keep)
type MergeLinkRow = tuple[int, int, int, str, bool]
type MergeDecision = tuple[int, str, int, int, int | None]

# семейные виды, проверяемые по графу при переносе; партнёры переносятся свободно
CHECKED_KINDS = ("parent", "spouse")

# поля профиля, которые у оставляемого заполняются из дубля, если у него пусто
MERGE_PROFILE = ("first_name", "middle_name", "phone", "email", "birth_date", "gender")


class MergeConflict(Exception):
    """Перенос связи нарушил бы семейное дерево: третий родитель, цикл, второй действующий супруг."""


def plan_link_moves(rows: list[MergeLinkRow], existing: dict[tuple[int, int, str], tuple[int, bool]],
                    family: list[FamilyRelation], keep_id: int, drop_id: int,
                    symmetric: frozenset[str]) -> list[MergeDecision]:
    """Что станет со связями дубля. Итог: moved — переносится; duplicate — такая уже есть у keep;
    removed — связь между самими объединяемыми; current — у keep с тем же человеком бывший брак,
    у дубля действующий: брак keep становится действующим, связь дубля удаляется. ``existing`` —
    связи keep: (a, b, kind) → (id, former); ``family`` — семейные связи графа обеих карточек
    без самого дубля. Нарушение дерева — MergeConflict до всякой записи."""
    taken = dict(existing)

    def sub(x: int) -> int:
        return keep_id if x == drop_id else x

    def has_current_spouse(x: int) -> bool:
        return any(not former for _, former in build_graph(family).spouses.get(x, ()))

    plan: list[MergeDecision] = []
    for row_id, row_a, row_b, kind, former in rows:
        a, b = sub(row_a), sub(row_b)
        if a == b:
            plan.append((row_id, "removed", a, b, None))
            continue
        mine = taken.get((a, b, kind)) or (taken.get((b, a, kind)) if kind in symmetric else None)
        if mine is not None:
            mine_id, mine_former = mine
            if kind == "spouse" and mine_former and not former:      # действующий брак важнее бывшего
                if has_current_spouse(a) or has_current_spouse(b):
                    raise MergeConflict("У гостя уже есть супруг(а)")
                family = [t for t in family if not (t[2] == "spouse" and {t[0], t[1]} == {a, b})]
                family.append((a, b, "spouse", False))
                plan.append((row_id, "current", a, b, mine_id))
            else:
                same_marriage = kind == "spouse" and mine_former == former
                plan.append((row_id, "duplicate", a, b, mine_id if same_marriage else None))
            continue
        if kind in CHECKED_KINDS:
            graph = build_graph(family)
            err = check_parent(b, a, graph) if kind == "parent" else check_spouse(a, b, graph)
            if not err and kind == "spouse" and not former and (has_current_spouse(a) or has_current_spouse(b)):
                err = "У гостя уже есть супруг(а)"
            if err:
                raise MergeConflict(err)
            family.append((a, b, kind, former))
        taken[(a, b, kind)] = (row_id, former)
        plan.append((row_id, "moved", a, b, None))
    return plan


def fill_missing(mine: dict, theirs: dict) -> list[str]:
    added = [k for k, v in theirs.items() if v not in (None, "") and mine.get(k) in (None, "")]
    mine.update({k: theirs[k] for k in added})
    return added


def merge_profile_values(keep: dict, drop: dict, *, external: bool) -> tuple[dict, dict]:
    """Слияние значений профиля → (обновления полей keep, отчёт о перенесённом). «Особый гость» —
    если он у любого из двоих; VIP-код дубля переходит, только если у оставляемого его нет;
    примечания — оба, через перевод строки. ``external`` — внешний идентификатор переходит
    (сам перенос с flush делает прикладной слой), в отчёте — сразу после полей MERGE_PROFILE."""
    updates: dict[str, Any] = {}
    profile = [k for k in MERGE_PROFILE if not keep.get(k) and drop.get(k)]
    updates.update({k: drop[k] for k in profile})
    if external:
        profile.append("external")
    if drop.get("special") and not keep.get("special"):
        updates["special"] = True
        profile.append("special")
    if keep.get("vip_code_id") is None and drop.get("vip_code_id") is not None:
        updates["vip_code_id"] = drop["vip_code_id"]
        profile.append("vip_code_id")
    note = (drop.get("note") or "").strip()
    if note and note not in (keep.get("note") or ""):
        updates["note"] = f"{(keep.get('note') or '').rstrip()}\n{note}" if (keep.get("note") or "").strip() else note
        profile.append("note")
    prefs = dict(keep.get("preferences") or {})
    pref_added = fill_missing(prefs, drop.get("preferences") or {})
    updates["preferences"] = prefs
    fields = dict(keep.get("fields") or {})
    fields_added = fill_missing(fields, drop.get("fields") or {})
    updates["fields"] = fields
    dates = list(keep.get("special_dates") or [])
    dates_added = [d for d in (drop.get("special_dates") or []) if d not in dates]
    updates["special_dates"] = dates + dates_added
    return updates, {"profile": profile, "preferences": pref_added, "fields": fields_added,
                     "special_dates": dates_added}


def not_carried(dropped: dict, kept: dict) -> dict:
    """Что из профиля дубля не перешло оставляемому (значения keep победили) — только это
    пишется в журнал: персональных данных в аудите — не больше необходимого."""
    out: dict = {}
    lost: Any
    for k, v in dropped.items():
        if k in ("id", "phone_display") or v in (None, "", [], {}) or v is False:
            continue
        if isinstance(v, dict):
            lost = {kk: vv for kk, vv in v.items() if vv not in (None, "") and kept[k].get(kk) != vv}
        elif isinstance(v, list):
            lost = [x for x in v if x not in kept[k]]
        elif k == "note":
            lost = v if v.strip() not in (kept[k] or "") else None
        else:
            lost = v if kept[k] != v else None
        if lost:
            out[k] = lost
    return out
