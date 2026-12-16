"""Виды заявлений, фирменные бланки и формирование заявления.

Вид заявления — код, название и текст с плейсхолдерами ``{field}``. Виды заводит объект в
«Настройки → Виды заявлений и шаблоны»; к виду привязывается смена словаря — из ячейки
графика печатается документ. Фирменный бланк ``<код>.docx`` перекрывает текст вида:
оформление бланка сохраняется, плейсхолдеры подставляются в него.

При изменении бланка приложение хранит предыдущую версию до завершения транзакции
и восстанавливает её при откате. Чтение ждёт завершения этой операции.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, replace

from pydantic import BaseModel

from app.core.errors import Conflict, NotFound, NotSupported, PayloadTooLarge, Validation
from app.core.format import hours_text
from app.core.principal import Principal
from app.modules.exchange.application.documents import DOCX_MEDIA_TYPE, docx_to_pdf

from ..domain.codes import CODE_RE
from ..ports.statements import Kind, StatementResources, TemplateFiles
from .doc_render import (
    PLACEHOLDER_HELP,
    build_sample_docx,
    build_values,
    pdf_available,
    pdf_status,
)
from .doc_templates import load_doc_templates

TEMPLATE_MAX_BYTES = 5 * 1024 * 1024

# встроенные виды без своего текста печатаются текстом из настроек объекта
FALLBACK_TEXT_KEY = {"vacation_paid": "vacation", "vacation_unpaid": "vacation_unpaid",
                     "day_off_hours": "day_off_hours", "time_off_request": "time_off_request"}


class KindIn(BaseModel):
    code: str
    name: str
    text: str = ""


class KindUpdate(BaseModel):
    name: str
    text: str = ""
    active: bool = True
    sort_order: int = 100


class RenderIn(BaseModel):
    """Данные заявления."""

    type: str
    employee_id: int
    date_from: str
    date_to: str
    format: str = "docx"        # docx | pdf
    from_time: str = ""         # «отпросился с 14:00…»
    until_time: str = ""        # «…до 16:00»
    hours: float | None = None
    intervals: str = ""         # перечень интервалов одной строкой («с 14:00 до 16:00 (2 ч) и …»)
    reason: str = ""            # вид отсутствия из словаря («Отпуск», «Выходной за часы»…)
    note: str = ""              # примечание из ячейки графика (приказ, причина)


def _kind(resources: StatementResources, code: str) -> Kind:
    kind = resources.store.by_code(code)
    if not kind:
        raise Validation(f"Неизвестный вид заявления: {code}")
    return kind


def _kind_by_id(resources: StatementResources, kind_id: int) -> Kind:
    kind = resources.store.by_id(kind_id)
    if not kind:
        raise NotFound("Вид заявления не найден")
    return kind


def kind_dict(kind: Kind, files: TemplateFiles) -> dict:
    info = files.info(kind.code)
    template = ({"uploaded": True, **asdict(info)} if info is not None
                else {"uploaded": False, "filename": None, "size": 0, "placeholders": []})
    return {**asdict(kind), "template": template}


# ─────────────────────────── виды заявлений ───────────────────────────

def kinds_view(resources: StatementResources) -> dict:
    """Виды заявлений с бланками, справка по плейсхолдерам и доступность PDF."""
    kinds = resources.store.kinds()
    return {"kinds": [kind_dict(k, resources.files) for k in kinds], "placeholders": PLACEHOLDER_HELP,
            "pdf_available": pdf_available(), "pdf": pdf_status()}


def create_kind(resources: StatementResources, principal: Principal, data: KindIn) -> dict:
    with resources.store.transaction():
        code = data.code.strip().lower()
        if not CODE_RE.match(code):
            raise Validation("Код вида: строчная латиница, цифры и «_», 2–40 символов, "
                             "начинается с буквы (например mat_aid)")
        if not data.name.strip():
            raise Validation("Название вида заявления не может быть пустым")
        if resources.store.kind_exists(code):
            raise Conflict(f"Вид заявления с кодом «{code}» уже есть")
        name = data.name.strip()
        resources.store.audit(principal, "statement_kind_create", code, {"name": name})
        kind = resources.store.create(code, name, data.text)
        return kind_dict(kind, resources.files)


def update_kind(resources: StatementResources, principal: Principal, kind_id: int, data: KindUpdate) -> dict:
    with resources.store.transaction():
        kind = _kind_by_id(resources, kind_id)
        if not data.name.strip():
            raise Validation("Название вида заявления не может быть пустым")
        kind = replace(kind, name=data.name.strip(), text=data.text, active=data.active, sort_order=data.sort_order)
        resources.store.update(kind)
        resources.store.audit(principal, "statement_kind_update", kind.code, {"name": kind.name})
        return kind_dict(kind, resources.files)


def delete_kind(resources: StatementResources, principal: Principal, kind_id: int) -> int:
    """Удалить вид заявления: у смен словаря, привязанных к нему, привязка очищается, бланк
    удаляется. Возвращает число очищенных смен."""
    code = resources.store.code_by_id(kind_id)
    if code is None:
        raise NotFound("Вид заявления не найден")
    with resources.files.edit(code), resources.store.transaction():
        kind = _kind_by_id(resources, kind_id)
        shifts = resources.store.clear_shifts(code)
        resources.store.delete(kind_id)
        resources.store.audit(principal, "statement_kind_delete", code, {"name": kind.name, "shifts_cleared": shifts})
        resources.store.flush()
        resources.files.delete(code)
    return len(shifts)


# ─────────────────────────── фирменные бланки ───────────────────────────

def sample(resources: StatementResources, code: str) -> tuple[bytes, str]:
    """Образец бланка с плейсхолдерами: его оформляют под фирменный стиль и загружают обратно."""
    kind = _kind(resources, code)
    return build_sample_docx(kind.code, kind.text), f"sample_{kind.code}.docx"


def upload_template(resources: StatementResources, principal: Principal, code: str, data: bytes, filename: str | None) -> dict:
    """Загрузить фирменный бланк вида — файл .docx не больше 5 МБ."""
    if not CODE_RE.fullmatch(code):
        raise Validation(f"Неизвестный вид заявления: {code}")
    with resources.files.edit(code), resources.store.transaction():
        _kind(resources, code)
        if len(data) > TEMPLATE_MAX_BYTES:
            raise PayloadTooLarge("Файл больше 5 МБ")
        try:
            meta = resources.files.save(code, data)
        except ValueError as exc:
            raise Validation(str(exc)) from exc
        resources.store.audit(principal, "doc_template_upload", code, {"filename": filename})
    return {"type": code, **asdict(meta)}


def remove_template(resources: StatementResources, principal: Principal, code: str) -> bool:
    """Удалить бланк вида; вид снова печатается своим текстом. Возвращает, был ли бланк."""
    if not CODE_RE.fullmatch(code):
        raise Validation(f"Неизвестный вид заявления: {code}")
    with resources.files.edit(code), resources.store.transaction():
        _kind(resources, code)
        resources.store.audit(principal, "doc_template_delete", code, {})
        resources.store.flush()
        return resources.files.delete(code)


# ─────────────────────────── формирование заявления ───────────────────────────

def _hours_between(from_time: str, until_time: str) -> float:
    """Часов между «с 14:00» и «до 16:00»; интервал через полночь тоже считается."""
    try:
        fh, fm = (int(x) for x in from_time.split(":"))
        th, tm = (int(x) for x in until_time.split(":"))
    except ValueError:
        return 0.0
    minutes = (th * 60 + tm) - (fh * 60 + fm)
    if minutes <= 0:
        minutes += 24 * 60
    return round(minutes / 60.0, 2)


def render(resources: StatementResources, principal: Principal, data: RenderIn) -> tuple[bytes, str, str]:
    """Сформировать заявление сотрудника. Возвращает содержимое, имя файла и тип содержимого.
    Формирование записывается в аудит и тогда, когда PDF собрать не удалось."""
    kind = _kind(resources, data.type)
    employee = resources.store.employee(data.employee_id)
    if not employee:
        raise NotFound("Сотрудник не найден")
    try:
        first = dt.date.fromisoformat(data.date_from)
        last = dt.date.fromisoformat(data.date_to)
    except ValueError:
        raise Validation("Даты должны быть в формате ГГГГ-ММ-ДД") from None
    if last < first:
        raise Validation("Дата окончания раньше даты начала")

    settings = load_doc_templates(resources.store)
    hours = data.hours
    if hours is None and data.from_time and data.until_time:
        hours = _hours_between(data.from_time, data.until_time)
    # {intervals}: готовый перечень отлучек либо один интервал из «с» и «до»
    intervals = data.intervals.strip()
    if not intervals and data.from_time and data.until_time:
        intervals = f"с {data.from_time} до {data.until_time} ({hours_text(hours or 0)} ч)"
    values = build_values(employee, first, last, extra={
        "company": settings["company"], "director": settings["director"],
        "from_time": data.from_time, "until_time": data.until_time,
        "hours": hours or 0, "reason": data.reason, "note": data.note, "intervals": intervals})
    fallback_key = FALLBACK_TEXT_KEY.get(kind.code)
    fallback = (kind.text or "").strip() or settings[fallback_key if fallback_key in settings else "vacation"]
    docx = resources.files.fill(kind.code, values, fallback)

    with resources.store.transaction():
        resources.store.audit(principal, "doc_render", kind.code, {
            "employee": employee.full_name, "period": f"{first}..{last}", "format": data.format,
            "time": f"{data.from_time}-{data.until_time}" if data.from_time else "",
        })

    name = f"{kind.code}_{first.isoformat()}_{employee.id}"
    if data.format == "docx":
        return docx, f"{name}.docx", DOCX_MEDIA_TYPE
    pdf, how = docx_to_pdf(docx, f"{kind.code}_{employee.id}.pdf")
    if pdf is None:
        raise NotSupported(f"PDF собрать не удалось: {how}. Скачайте DOCX — он откроется "
                           "в Word/Pages/LibreOffice, из него можно напечатать напрямую.")
    return pdf, f"{name}.pdf", "application/pdf"
