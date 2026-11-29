"""Недостатки ночной смены и их отправка службам (этап 5).

Use-case'ы экрана «Недостатки смены»: собрать позиции к отправке, показать
предпросмотр, отправить вручную (всё скопом или выбранное) и отдать общий журнал.

Границы: ход смены не знает про транспорт, транспорт (модуль ``notify``) — про ночной
отчёт; связывает их этот модуль. Отправка ведёт транзакции сама: очередь и пометки позиций
фиксируются до обращения к сети.

Правила отправки:
  * только вручную: ни закрытие объекта, ни закрытие смены ничего не отправляют;
  * отправка — право night.dispatch, по умолчанию у всех ролей;
  * отправленное помечается и повторно не уходит;
  * если недостаток исправили ПОСЛЕ отправки — не отправляем ничего
    (ни «исправлено», ни отзыва сообщения);
  * «Не проверено» включается в отчёт отдельным блоком;
  * общая служба у нескольких получателей не объединяется: каждая служба получает
    своё сообщение со своим составом.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.errors import Conflict, Validation
from app.core.startup_lock import try_lock
from app.core.time import local_now
from app.modules.notify.application.config import load_config
from app.modules.notify.application.dispatch import (
    QUEUED,
    SENDING,
    GroupHooks,
    dispatch_dict,
    is_definite_failure,
    journal_of,
    queue_group,
    register_group_hooks,
    run_outbox,
)
from app.modules.notify.application.recipients import group_by_service, message_context
from app.modules.notify.application.templates import PLACEHOLDERS, render_template, template_of

from ..adapters.orm import NightCheckItem, NightReport
from .night import defects_of, duty_of
from .shift import get_report

DOMAIN = "night"


def _lock_items(db: Session, ids: list[int]) -> dict[int, NightCheckItem]:
    items = db.scalars(select(NightCheckItem).where(NightCheckItem.id.in_(ids))
                       .order_by(NightCheckItem.id).with_for_update()
                       .execution_options(populate_existing=True))
    return {item.id: item for item in items}


def _release_group(db: Session, group_id: int) -> None:
    db.execute(update(NightCheckItem).where(NightCheckItem.dispatch_id == group_id)
               .values(dispatch_id=None, dispatched_at=None))


def _retry_group(db: Session, group_id: int, ids: list[int]) -> None:
    items = _lock_items(db, ids)
    if any(item.dispatch_id != group_id and (item.dispatch_id is not None or item.dispatched_at is not None)
           for item in items.values()):
        raise Conflict("Эти замечания вошли в более новую отправку. Обновите журнал")
    marked_at = local_now()
    for item in items.values():
        if item.dispatch_id is None:
            item.dispatch_id = group_id
            item.dispatched_at = marked_at


def register_dispatch_hooks() -> None:
    register_group_hooks(DOMAIN, GroupHooks(_release_group, _retry_group))


def _report_brief(rep: NightReport) -> dict:
    return {"id": rep.id, "date": rep.date.isoformat(), "shift_label": rep.shift_label,
            "status": rep.status, "readonly": rep.status == "closed"}


def defects_payload(db: Session, report_id: int) -> dict:
    """Данные экрана «Недостатки смены»: позиции, группы по службам, журнал, шаблон."""
    rep = get_report(db, report_id)
    data = defects_of(db, rep)
    cfg = load_config(db)
    return {
        "report": _report_brief(rep),
        "duty": duty_of(rep),
        "counts": data["counts"],
        "items": data["items"],
        "groups": group_by_service(db, data["items"]),
        "dispatches": [dispatch_dict(d) for d in journal_of(db, DOMAIN, rep.id, limit=50)],
        "template": {"text": template_of(db, DOMAIN), "placeholders": PLACEHOLDERS.get(DOMAIN, [])},
        "transport": {"telegram": cfg.telegram_ready, "email": cfg.email_ready},
    }


def preview_message(db: Session, rep: NightReport, group: dict,
                    author: str = "") -> str:
    """Текст сообщения службе — тот же рендер, что при отправке (предпросмотр)."""
    ctx = message_context(_report_brief(rep) | {"sent_time": f"{local_now():%H:%M}"},
                          group, duty_of(rep), author or "—")
    return render_template(template_of(db, DOMAIN), ctx)


def _selected(data: dict, mode: str, item_ids: Optional[list[int]], service_ids: Optional[list[int]]) -> list[dict]:
    """Позиции к отправке: всё неотправленное либо выбранное, при необходимости — только
    по указанным службам."""
    rows = [d for d in data["items"] if d["sendable"]]
    if mode == "selected":
        wanted = {int(i) for i in (item_ids or [])}
        rows = [d for d in rows if d["id"] in wanted]
    if service_ids:
        allowed = {int(i) for i in service_ids}
        rows = [d for d in rows if d.get("service_id") in allowed]
    return rows


def preview_messages(db: Session, principal: Principal, report_id: int, *, mode: str = "all",
                     item_ids: Optional[list[int]] = None, service_ids: Optional[list[int]] = None) -> list[dict]:
    """Что именно уйдёт каждой службе — без отправки."""
    rep = get_report(db, report_id)
    out = []
    for group in group_by_service(db, _selected(defects_of(db, rep), mode, item_ids, service_ids)):
        if not [d for d in group["defects"] if d["sendable"]]:
            continue
        out.append({"service_id": group["service_id"], "service_name": group["service_name"],
                    "channels": group["channels"], "problems": group["problems"],
                    "defects": group["counts"]["sendable"],
                    "message": preview_message(db, rep, group, principal.name)})
    return out


def dispatch_defects(db: Session, principal: Principal, report_id: int, *,
                     mode: str = "all", item_ids: Optional[list[int]] = None,
                     service_ids: Optional[list[int]] = None,
                     bot=None, mailer=None) -> dict:
    """Отправить недостатки службам вручную: всё скопом (mode="all") или выбранное.

    Возвращает {"sent", "failed", "queued", "marked", "dispatches", "skipped"}: queued —
    доставки, которые ещё идут (их взял фоновый отправщик); skipped — группы, которым
    отправить нельзя (нет канала/получателя, служба отключена), с причинами — их
    показывает интерфейс, а не прячет в ошибку.

    CONC-02 (outbox): под замком — только очередь: строки журнала queued и пометки
    «отправлено» одним commit ДО сети. Двойной клик, повтор после таймаута и второй
    супервайзер получат 409 или «всё уже отправлено»; падение процесса посреди доставки
    не дублирует сообщения (строка остаётся в sending → «статус неизвестен»).
    """
    rep = get_report(db, report_id)
    with try_lock("night-dispatch") as got:
        if not got:
            raise Conflict("Отправка недостатков уже идёт — дождитесь её и обновите экран")
        db.expire_all()     # пометки «отправлено» читаем после замка, не из загруженного до него
        cfg, plan, skipped = _queue_defects(db, rep, principal, mode=mode, item_ids=item_ids,
                                            service_ids=service_ids)
    # сеть — вне замка: очередь закоммичена, позиции помечены
    run_outbox(db, ids=[r.id for _, rows in plan for r in rows], cfg=cfg, bot=bot, mailer=mailer)
    db.expire_all()
    sent = failed = queued = marked = 0
    dispatches: list[dict] = []
    for ids, rows in plan:
        dispatches += [dispatch_dict(r) for r in rows]
        sent += sum(r.status == "sent" for r in rows)
        failed += sum(r.status == "failed" for r in rows)
        queued += sum(r.status in (QUEUED, SENDING) for r in rows)
        if not all(is_definite_failure(r) for r in rows):
            marked += len(ids)
    return {"sent": sent, "failed": failed, "queued": queued, "marked": marked,
            "dispatches": dispatches, "skipped": skipped}


def _queue_defects(db: Session, rep: NightReport, principal: Principal, *, mode: str,
                   item_ids: Optional[list[int]], service_ids: Optional[list[int]]):
    """Очередь отправки и пометки позиций одним commit; сети здесь нет.
    Возвращает (cfg, [(id позиций, строки журнала группы)], skipped)."""
    cfg = load_config(db)
    if not cfg.telegram_ready and not cfg.email_ready:
        raise Conflict("Доставка не настроена: заполните токен бота или почту "
                       "в «Настройки → Чаты и Почта»")

    if mode not in ("all", "selected"):
        raise Validation("Режим отправки: all или selected")

    rows = _selected(defects_of(db, rep), mode, item_ids, service_ids)
    locked = _lock_items(db, [row["id"] for row in rows])
    # Пока ждали блокировки, повтор из журнала мог зарезервировать те же позиции.
    rows = [row for row in rows if row["id"] in locked and locked[row["id"]].dispatched_at is None
            and locked[row["id"]].answer != "ok"]
    if not rows:
        raise Validation("Не выбрано ни одного недостатка для отправки "
                         "(возможно, всё уже отправлено или исправлено после отправки)")

    author = principal.actor_label
    ts = local_now()
    plan: list[tuple[list[int], list]] = []
    skipped: list[dict] = []

    for group in group_by_service(db, rows):
        sendable = [d for d in group["defects"] if d["sendable"]]
        if not sendable:
            continue
        if group["problems"] or not group["channels"]:
            skipped.append({"service_id": group["service_id"],
                            "service_name": group["service_name"],
                            "defects": len(sendable),
                            "problems": group["problems"] or ["канал доставки не заполнен"]})
            continue
        journal = queue_group(db, domain=DOMAIN, ref_id=rep.id, actor_id=principal.user.id,
                              actor_name=author, group=group,
                              message=preview_message(db, rep, group, author),
                              subject=f"Ночной отчёт {rep.date:%d.%m.%Y} · {group['service_name']}")
        if not journal:
            continue
        ids = [d["id"] for d in sendable]
        for item_id in ids:
            ni = locked[item_id]
            ni.dispatch_id = journal[0].id
            ni.dispatched_at = ts
        plan.append((ids, journal))
    audit(db, principal, "night_dispatch", f"report:{rep.id}",
          {"mode": mode, "queued": sum(len(j) for _, j in plan),
           "items": sum(len(i) for i, _ in plan),
           "skipped": [s["service_name"] for s in skipped]})
    db.commit()
    return cfg, plan, skipped


def report_journal(db: Session, report_id: int, limit: int = 50) -> list[dict]:
    """Журнал отправок смены — строки общего журнала доставки."""
    rep = get_report(db, report_id)
    return [dispatch_dict(d) for d in journal_of(db, DOMAIN, rep.id, limit=limit)]
