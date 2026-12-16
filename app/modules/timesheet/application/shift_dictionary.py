"""Словарь «Смены и отсутствия» и значения Табеля: справочник Графика с ревизиями."""
from __future__ import annotations

from pydantic import BaseModel, field_validator

from app.core.errors import Conflict, NotFound
from app.core.format import normalize_hex_color
from app.core.principal import Principal
from app.core.time import local_date

from ..ports.shift_dictionary import ShiftDictionary, ShiftRow
from .dates import parse_date
from .months import month_period
from .shiftrev import REV_FIELDS, add_revision, archive_shift, freeze_before_update


# ──────────────────────────────── смены (словарь) ────────────────────────────────
def _shift_dict(s: ShiftRow, revisions: int = 0) -> dict:
    return {
        "id": s.id, "code": s.code, "name": s.name,
        "kind": s.kind, "start_time": s.start_time, "end_time": s.end_time,
        "overnight": s.overnight, "color": s.color,
        "sort_order": s.sort_order, "is_working": s.is_working,
        "counts_as_worked": s.counts_as_worked, "is_default_off": s.is_default_off,
        "planned_hours": s.planned_hours, "active": s.active,
        "doc_type": s.doc_type or "",
        "punch_in_allowed": bool(s.punch_in_allowed), "punch_out_allowed": bool(s.punch_out_allowed),
        "archived": bool(s.archived_at) or not s.active,
        "archived_at": s.archived_at.isoformat() if s.archived_at else None,
        "revisions": revisions,
    }


def tabel_values(store: ShiftDictionary) -> list[dict]:
    """Значения рабочего дня для выбора в карточке сотрудника и диалогах перевода:
    строки CFG-WINDOWS кодов, несущих часы, — код, часы и окно."""
    _today = local_date()
    st = store.settings(month_period(_today.year, _today.month))
    rows = store.codes()
    out = []
    for key, w in sorted(st.windows.items(), key=lambda kv: (kv[0].split(" ")[0], w_start(kv[1]))):
        code, _, hours = key.partition(" ")
        row = rows.get(code) or {}
        if not row.get("carries_hours"):
            continue
        out.append({"value": key, "code": code, "hours": hours,
                    "title": row.get("title") or code,
                    "start_hm": f"{w.start_minute // 60:02d}:{w.start_minute % 60:02d}",
                    "end_hm": f"{w.end_minute // 60:02d}:{w.end_minute % 60:02d}"})
    return out


def w_start(w) -> int:
    return w.start_minute


def list_shift_types(store: ShiftDictionary, include_archived: bool = False) -> list[dict]:
    """Словарь смен. Архивные (удалённые) скрыты: в прошлом они продолжают считаться,
    но в новых ячейках недоступны. include_archived=true — показать и их.
    Чтение — любому вошедшему (нужно батлерам для легенды графика), правки — менеджерам."""
    types = store.shifts(include_archived)
    counts = store.counts([t.id for t in types])
    return [_shift_dict(t, counts.get(t.id, 0)) for t in types]


def tabel_codes(store: ShiftDictionary) -> list[dict]:
    """Словарь кодов Табеля для редактора смены (T1).

    Поле «код в табеле» — выбор из существующих кодов CFG-DAY-CODES, а не свободный
    текст: именно код определяет стандартное окно дня и значение Табеля при
    автозаполнении из циклов. Чтение — любому вошедшему (как у списка смен):
    справочник нужен и легенде, и редактору.
    """
    return list(store.codes().values())


class ShiftTypeIn(BaseModel):
    code: str
    name: str
    kind: str = "work"
    start_time: str = ""
    end_time: str = ""
    overnight: bool = False
    color: str = "#6b7280"
    sort_order: int = 100
    is_working: bool = True
    counts_as_worked: bool = True
    is_default_off: bool = False
    doc_type: str = ""              # какой документ печатаем по этому отсутствию
    punch_in_allowed: bool = True   # можно ли жать «Пришёл» во время этой смены/отсутствия
    punch_out_allowed: bool = True  # можно ли жать «Ушёл»
    effective_from: str | None = None  # изменения вступают в силу с даты; прошлое не меняется

    @field_validator("color", mode="before")
    @classmethod
    def _valid_color(cls, v):
        return normalize_hex_color(v, "#6b7280")


def create_shift_type(store: ShiftDictionary, principal: Principal, payload: ShiftTypeIn) -> dict:
    with store.transaction():
        if store.by_code(payload.code) is not None:
            raise Conflict("Такой код смены уже существует")
        data = payload.model_dump()
        data.pop("effective_from", None)
        st = store.create(data)
        store.audit(principal, "shift_type_create", payload.code, payload.model_dump())
        store.flush()
        return _shift_dict(st)


def update_shift_type(store: ShiftDictionary, principal: Principal, type_id: int, payload: ShiftTypeIn) -> dict:
    """Правка смены НЕ ломает прошлое: старые значения фиксируются ревизией,
    новые действуют с `effective_from` (по умолчанию — с сегодняшнего дня).
    Отработанные смены в прошлых месяцах считаются по прежним часам."""
    with store.transaction():
        st = store.find(type_id)
        if not st:
            raise NotFound("Тип смены не найден")
        data = payload.model_dump()
        eff_raw = data.pop("effective_from", None)
        eff = parse_date(eff_raw) or local_date()

        new_code = data.get("code") or st.code
        if new_code != st.code and store.by_code(new_code) is not None:
            raise Conflict("Такой код смены уже существует")
        if st.is_default_off and not data.get("is_default_off", True):
            if not store.has_other_default(st.id):
                raise Conflict("Это единственная смена «выходной по умолчанию»: "
                                           "сначала отметьте признаком другую смену")

        changes = {f: (getattr(st, f), data[f]) for f in REV_FIELDS
                   if f in data and getattr(st, f) != data[f]}
        if changes:
            # снимок прежних значений — они продолжат действовать для дат до `eff`
            freeze_before_update(store, st, eff)
            for k, v in data.items():
                setattr(st, k, v)
            add_revision(store, st, eff)
            store.audit(principal, "shift_type_update", st.code,
                  {"changes": {k: [str(a), str(b)] for k, (a, b) in changes.items()},
                   "effective_from": eff.isoformat()})
            store.flush()   # график читается по ревизиям; УТ движок v4 считает при чтении
        else:
            for k, v in data.items():
                setattr(st, k, v)
            store.audit(principal, "shift_type_update", st.code, payload.model_dump())
        store.flush()
        revisions = store.counts([st.id]).get(st.id, 0)
        return _shift_dict(st, revisions)


def archive_shift_type(store: ShiftDictionary, principal: Principal, type_id: int) -> dict:
    """«Удаление» смены из словаря = АРХИВАЦИЯ: прошлые графики и табели продолжают
    считаться по ней, но в новых ячейках она недоступна."""
    with store.transaction():
        st = store.find(type_id)
        if not st:
            raise NotFound("Тип смены не найден")
        if st.archived_at or not st.active:
            raise Conflict("Смена уже в архиве")
        if st.is_default_off:
            raise Conflict("Нельзя архивировать смену «выходной по умолчанию»: "
                                       "её использует базовый цикл. Сначала назначьте признак другой смене.")
        archive_shift(store, st)
        store.audit(principal, "shift_type_archive", st.code,
              {"note": "прошлые ячейки продолжают считаться по этой смене"})
        store.flush()
        return _shift_dict(st)


def restore_shift_type(store: ShiftDictionary, principal: Principal, type_id: int) -> dict:
    """Вернуть смену из архива в словарь."""
    with store.transaction():
        st = store.find(type_id)
        if not st:
            raise NotFound("Тип смены не найден")
        st.active = True
        st.archived_at = None
        store.audit(principal, "shift_type_restore", st.code)
        return _shift_dict(st)


def revisions(store: ShiftDictionary, type_id: int) -> dict:
    """История значений смены: какие часы действовали в прошлом."""
    st = store.find(type_id)
    if not st:
        raise NotFound("Тип смены не найден")
    revs = store.history(type_id)
    return {"current": _shift_dict(st),
            "revisions": [{"valid_from": r.valid_from.isoformat(),
                           **{f: getattr(r, f) for f in REV_FIELDS}} for r in revs]}
