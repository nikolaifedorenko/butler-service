"""Справочник VIP-кодов гостя (спецификация правил сопровождения §3): код — текст из цифр
(«03» ≠ «3»), правило сопровождения и коэффициент нагрузки. Не версионируется; использованный код
не удаляется, а уходит в архив. Образец — справочник видов категорий (fund_drafts.save_kind).
Транзакцией управляет вызывающий сценарий."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.modules.fund.application.fund import FundConflict, FundError

from ..ports.dictionaries import GuestDictionaries, Vip

CODE_RE = re.compile(r"[0-9]{1,8}")
FACTOR_MIN, FACTOR_MAX = Decimal("0.1"), Decimal("99")
SORT_RANGE = (-100_000, 100_000)


def normalize_code(raw: str) -> str:
    """Код без пробелов по краям; только цифры, 1–8 знаков (ведущий ноль значим)."""
    code = raw.strip() if isinstance(raw, str) else ""
    if not CODE_RE.fullmatch(code):          # [0-9], не \d: арабские и прочие цифры — не код
        raise FundError("Код — от одной до восьми цифр")
    return code


def code_dict(c: Vip[Decimal]) -> dict:
    return {"id": c.id, "code": c.code, "title": c.title, "escorted": bool(c.escorted),
            "factor": float(c.factor), "sort_order": c.sort_order, "archived": bool(c.archived)}


def _row(store: GuestDictionaries[Decimal], code_id: int) -> Vip[Decimal]:
    row = store.code(code_id)
    if row is None:
        raise FundError("Кода нет в справочнике")
    return row


def _factor(v) -> Decimal:
    try:
        f = Decimal(str(v)) if not isinstance(v, bool) else None
    except InvalidOperation:
        f = None
    if f is None or not f.is_finite() or not FACTOR_MIN <= f <= FACTOR_MAX:
        raise FundError(f"Коэффициент — число от {FACTOR_MIN} до {FACTOR_MAX}")
    return f.quantize(Decimal("0.01"))


def _sort_order(v) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not SORT_RANGE[0] <= v <= SORT_RANGE[1]:
        raise FundError(f"Порядок — целое число от {SORT_RANGE[0]} до {SORT_RANGE[1]}")
    return v


def save_code(store: GuestDictionaries[Decimal], data: dict, code_id: int | None) -> int:
    """Создаёт или правит код. Не заданное при правке остаётся прежним; у нового: пустое
    название, escorted = false, коэффициент 1, порядок 100. Занятый код — FundConflict."""
    store.lock()
    row = _row(store, code_id) if code_id is not None else None
    code = normalize_code(data.get("code", row.code if row else ""))
    title = str(data.get("title", row.title if row else "") or "").strip()
    if len(title) > 80:
        raise FundError("Название — не длиннее 80 символов")
    factor = _factor(data.get("factor", row.factor if row else 1))
    sort_order = _sort_order(data.get("sort_order", row.sort_order if row else 100))
    escorted = data.get("escorted", row.escorted if row else False)
    if not isinstance(escorted, bool):
        raise FundError("«Сопровождается» — да или нет")
    taken = store.code_id(code)
    if taken is not None and taken != code_id:
        raise FundConflict(f"Код «{code}» уже есть")
    if row is None:
        row = store.new_code()
    row.code, row.title, row.escorted, row.factor, row.sort_order = code, title, escorted, factor, sort_order
    store.flush()
    return row.id


def archive_code(store: GuestDictionaries[Decimal], code_id: int, archived: bool) -> None:
    store.lock()
    _row(store, code_id).archived = archived
    store.flush()


def delete_code(store: GuestDictionaries[Decimal], code_id: int, *, used_elsewhere: bool = False) -> None:
    """Код, стоящий у гостя или в брони, не удаляется — FundConflict (отправьте в архив).
    ``used_elsewhere`` — код стоит там, куда ``guests`` не заглядывает (в брони): это знает
    вызывающий слой выше."""
    store.lock()
    row = _row(store, code_id)
    used = used_elsewhere or store.used_by_guest(code_id)
    if used:
        raise FundConflict("Код используется — отправьте его в архив")
    store.delete_code(row)
    store.flush()


def check_selectable(store: GuestDictionaries[Decimal], code_id: int | None, current: int | None) -> None:
    """Код можно выбрать для гостя или брони: он есть и не в архиве. Архивный, уже стоящий
    (code_id == current), можно оставить; выбрать заново — нельзя."""
    if code_id is None:
        return
    row = store.code(code_id) if isinstance(code_id, int) and not isinstance(code_id, bool) else None
    if row is None:
        raise FundError("Кода нет в справочнике")
    if row.archived and code_id != current:
        raise FundError(f"Код «{row.code}» в архиве")
