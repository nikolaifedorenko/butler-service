"""Отправка и общий журнал (этап 5).

Правила отправки:
  * отправка ТОЛЬКО вручную — никакой автоотправки при закрытии объекта или смены;
  * отправка — право night.dispatch (по умолчанию у всех ролей); отправленное помечается;
  * всё скопом или выборочно (состав фиксируется в журнале снимком);
  * если недостаток исправили после отправки — ничего не отправляем повторно
    (ни «исправлено», ни отзыва сообщения);
  * общая служба у нескольких получателей не объединяется: каждая служба шлёт своё
    сообщение всем своим получателям.

Журнал ``notify_dispatches`` общий для всех разделов (domain + ref_id), поэтому
повторная отправка и экран журнала работают одинаково и для ночного отчёта, и для
любого раздела, который подключится позже.
"""
from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.core.media import ALLOWED_EXT, ALLOWED_VIDEO_EXT, BASE_DIR
from app.core.operation import Commit
from app.core.request_trace import job_attempt, request_id, trace_event
from app.core.time import local_iso, local_now

from ..adapters.transports.email import send_mail, split_addresses
from ..adapters.transports.telegram import TelegramBot, text_chunks
from ..ports.outbox import QUEUED, SENDING, Delivery, NewDelivery, Outcome, Receipt
from ..ports.store import NotifyStore
from ..ports.transports import PartialMailDelivery, TransportError, UnknownDelivery
from .config import NotifyConfig, load_config

# Telegram-альбом ограничен 10 файлами; шлём поштучно, но без фанатизма —
# остальное упоминаем в тексте, чтобы сообщение не уезжало минутами.
MAX_FILES_PER_MESSAGE = 10

CHANNEL_TITLES = {"telegram": "чат Telegram", "email": "письмо"}

# Outbox: строка журнала пишется ДО сети —
# queued → sending → sent | failed. Падение процесса не теряет отправку и не дублирует её.
STATUS_TITLES = {QUEUED: "в очереди", SENDING: "отправляется", "sent": "отправлено", "failed": "ошибка"}
# После каждой подтверждённой части Telegram обновляем время активной отправки.
STALE_SENDING = dt.timedelta(minutes=30)
UNKNOWN_PREFIX = "Статус доставки неизвестен"
UNKNOWN_DELIVERY = (f"{UNKNOWN_PREFIX}: отправку прервал перезапуск сервера. "
                    "Проверьте у получателя, прежде чем повторять")


@dataclass(frozen=True)
class GroupHooks:
    release: Callable[[Commit, int], None]
    retry: Callable[[Commit, int, list[int]], None]


_group_hooks: dict[str, GroupHooks] = {}


def register_group_hooks(domain: str, hooks: GroupHooks) -> None:
    """Обновления предметных пометок, атомарные со сменой статуса доставки."""
    _group_hooks[domain] = hooks


@dataclass
class Attachment:
    """Вложение — путь к файлу, а не байты (PERF-04): Telegram получает файл потоком с диска,
    письмо читает его только при сборке. Раньше все вложения рассылки (до 10 видео по 50 МБ)
    читались в память заранее."""
    name: str
    path: Path
    mime: str
    photo_id: int


def attachments_of(db: Commit, photo_ids: Sequence) -> list[Attachment]:
    """Файлы вложений из хранилища. Удалённые по сроку хранения пропускаем:
    сообщение уходит без них, а в журнале остаётся фактическое число вложений."""
    store = notify_store(db)
    out: list[Attachment] = []
    for pid in photo_ids or []:
        try:
            photo = store.photo(int(pid))
        except (TypeError, ValueError):
            continue
        if photo is None or not photo.path:
            continue
        path = BASE_DIR / photo.path
        if not path.is_file():
            continue
        ext = path.suffix.lower().lstrip(".")
        mime = ALLOWED_EXT.get(ext) or ALLOWED_VIDEO_EXT.get(ext) or "application/octet-stream"
        out.append(Attachment(name=photo.filename or path.name, path=path, mime=mime, photo_id=photo.id))
    return out


def _email_parts(attachments: Sequence[Attachment]) -> list[tuple[str, bytes, str]]:
    """Письмо собирается целиком в памяти (base64) — читаем файлы только здесь; пропавший
    после выборки файл пропускаем, как и раньше."""
    out = []
    for a in attachments:
        try:
            out.append((a.name, a.path.read_bytes(), a.mime))
        except OSError:
            continue
    return out


def _deliver_telegram(client: TelegramBot, chat_id: int, message: str, attachments: Sequence[Attachment],
                      progress: dict | None, confirm: Callable[[dict], None] | None) -> str:
    progress = progress or {
        "media_total": len(attachments),
        "media_ids": [a.photo_id for a in attachments[:MAX_FILES_PER_MESSAGE]],
        "receipts": {},
    }
    # Состав и примечание о лимите остаются теми же, даже если файл удалили между попытками.
    total = progress["media_total"]
    if total > MAX_FILES_PER_MESSAGE:
        message += f"\n\n(вложений {total}, к отправке выбраны первые {MAX_FILES_PER_MESSAGE})"
    receipts = progress["receipts"].copy()

    def remember(key: str, message_id: int) -> None:
        receipts[key] = message_id
        if confirm:
            confirm({**progress, "receipts": receipts.copy()})

    for index, chunk in enumerate(text_chunks(message)):
        key = f"text:{index}"
        if key not in receipts:
            remember(key, client.send_message(chat_id, chunk))

    files = {a.photo_id: a for a in attachments}
    for index, photo_id in enumerate(progress["media_ids"]):
        key = f"media:{index}"
        if key in receipts:
            continue
        attachment = files.get(photo_id)
        message_id = (client.send_media_part(chat_id, attachment.name, attachment.path, attachment.mime)
                      if attachment is not None else None)
        if message_id is None:
            raise TransportError(f"Вложение {photo_id} недоступно для отправки в Telegram")
        remember(key, message_id)
    return str(receipts["text:0"])


def deliver(*, cfg: NotifyConfig, channel: str, target: str, message: str,
            subject: str = "", attachments: Sequence[Attachment] = (),
            cc: Sequence[str] = (), bot: TelegramBot | None = None,
            mailer=None, telegram_progress: dict | None = None,
            confirm_telegram: Callable[[dict], None] | None = None,
            smtp_pending: Sequence[str] = (),
            email_parts: Sequence[tuple[str, bytes, str]] | None = None) -> str:
    """Доставить одно сообщение одним каналом. Возвращает external_id.

    Транспорт можно подменить (bot/mailer) — так делают тесты: прогон не выходит
    в интернет. Ошибка доставки — TransportError с текстом для журнала.
    """
    if channel == "telegram":
        client = bot or TelegramBot(cfg.telegram_token, cfg.telegram_api, cfg.timeout)
        return _deliver_telegram(client, int(target), message, attachments, telegram_progress, confirm_telegram)
    if channel == "email":
        recipients = split_addresses(target)
        cc = [address for address in dict.fromkeys(cc) if address not in recipients]
        if smtp_pending:
            pending = set(smtp_pending)
            recipients = [address for address in recipients if address in pending]
            cc = [address for address in cc if address in pending]
        return send_mail(cfg, to=recipients, cc=cc, subject=subject or "Уведомление", body=message,
                         attachments=_email_parts(attachments) if email_parts is None else email_parts,
                         mailer=mailer)
    raise TransportError(f"Неизвестный канал доставки: {channel}")


def _delivery_unknown(d: Delivery) -> bool:
    return d.status == "failed" and (d.error or "").startswith(UNKNOWN_PREFIX)


def is_definite_failure(d: Delivery) -> bool:
    """Можно ли создать новую отправку, не рискуя повторить уже доставленные части."""
    return (d.status == "failed" and not _delivery_unknown(d)
            and not d.telegram_progress.get("receipts") and not d.smtp_pending)


def dispatch_dict(d: Delivery) -> dict:
    """Строка общего журнала для интерфейса."""
    items = d.items
    status_title = STATUS_TITLES.get(d.status, d.status)
    if _delivery_unknown(d):
        status_title = "итог неизвестен"
    elif d.status == "failed" and not is_definite_failure(d):
        status_title = "частично отправлено"
    return {
        "id": d.id, "domain": d.domain, "ref_id": d.ref_id,
        "ts": local_iso(d.ts, "seconds"),
        "actor_name": d.actor_name or "",
        "recipient_id": d.recipient_id, "recipient_name": d.recipient_name or "",
        "channel": d.channel, "channel_title": CHANNEL_TITLES.get(d.channel, d.channel),
        "target": d.target, "subject": d.subject or "", "message": d.message or "",
        "items": items, "items_count": len(items), "media_count": d.media_count,
        "status": d.status, "status_title": status_title,
        "error": d.error or "", "external_id": d.external_id or "",
        "attempts": d.attempts or 1,
        "can_retry": d.status == "failed",
    }


_notify_store: Callable[[Commit], NotifyStore]


def set_notify_store(factory: Callable[[Commit], NotifyStore]) -> None:
    global _notify_store
    _notify_store = factory


def notify_store(db: Commit) -> NotifyStore:
    return _notify_store(db)


def journal_of(db: Commit, domain: str, ref_id: int | None = None,
               limit: int = 200) -> list[Delivery]:
    """Строки общего журнала раздела (или всего приложения, если ref_id не задан)."""
    return list(notify_store(db).by_domain(domain, ref_id, max(1, min(limit, 500))))


def queue_group(db: Commit, *, domain: str, ref_id: int, actor_id: int | None,
                actor_name: str, group: dict, message: str, subject: str = "") -> list[Delivery]:
    """Поставить сообщения группы недостатков в очередь (outbox): по строке журнала на
    доставку, status=queued, без сети. Отправляет run_outbox() после commit очереди.

    Каналы службы независимы: чат и письмо уходят оба, если включены (решение
    владельца). Сбой одного канала не отменяет другой — статус пишется по каждой
    доставке отдельно.
    """
    snapshot = [{"id": d["id"], "area": d.get("area"), "text": d.get("text"),
                 "comment": d.get("comment"), "kind": d.get("kind")}
                for d in group.get("defects", []) if d.get("sendable")]
    media_ids = [p["id"] for d in group.get("defects", []) if d.get("sendable")
                 for p in (d.get("media") or [])]
    rows: list[Delivery] = []

    targets: list[tuple[str, str, str, tuple]] = []      # (channel, target, subject, cc)
    if group.get("use_telegram") and group.get("chat_ids"):
        targets += [("telegram", str(cid), "", ()) for cid in group["chat_ids"]]
    if group.get("use_email") and group.get("email_to"):
        targets.append(("email", ", ".join(group["email_to"]), subject,
                        tuple(group.get("email_copy") or ())))

    store = notify_store(db)
    for channel, target, subj, cc in targets:
        delivery = NewDelivery(
            domain=domain, ref_id=ref_id, ts=local_now(), request_id=request_id.get(),
            actor_user_id=actor_id, actor_name=actor_name,
            recipient_id=group.get("service_id"), recipient_name=group.get("service_name") or "",
            channel=channel, target=target, subject=subj, message=message,
            cc=list(cc), items=copy.deepcopy(snapshot), media=list(media_ids),
            media_count=len(media_ids), status=QUEUED, attempts=0)
        rows.append(store.enqueue(delivery))
    store.flush()
    if rows:
        for row in rows:
            row.group_id = rows[0].id
    return rows


def claim(db: Commit, row_id: int, from_status: str) -> bool:
    """Взять строку журнала в отправку: from_status → sending одним UPDATE и commit ДО сети.
    Второй отправитель (двойной повтор, фоновая доотправка, другой воркер) получит False."""
    store = notify_store(db)
    with notify_store(db).transaction():
        if from_status == "failed":
            group_id = store.group_id(row_id)
            if group_id is not None:
                store.lock_group(group_id)
        taken = store.take(row_id, from_status, local_now())
        if taken is None:
            return False
        hooks = _group_hooks.get(taken.domain)
        if from_status == "failed" and hooks is not None and taken.group_id is not None:
            hooks.retry(db, taken.group_id, [item["id"] for item in taken.items])
        return True


class _ClaimLost(Exception):
    """Попытка истекла, пока ожидали ответ Telegram."""


def _telegram_media_count(progress: dict) -> int:
    return sum(key.startswith("media:") for key in progress.get("receipts", {}))


def _release_failed_group(db: Commit, row: Delivery) -> None:
    hooks = _group_hooks.get(row.domain)
    if hooks is None or row.group_id is None or not is_definite_failure(row):
        return
    group = notify_store(db).group(row.group_id)
    if group and all(is_definite_failure(delivery) for delivery in group):
        hooks.release(db, row.group_id)


def _delivery_context(origin: str | None) -> dict[str, str | int | None]:
    fields: dict[str, str | int | None] = {"origin_request_id": origin, "request_id": request_id.get() or origin}
    if worker := job_attempt.get():
        fields.update(job_id=worker[0], job_attempt=worker[1])
    return fields


def _delivery_trace(row: Delivery) -> dict[str, str | int | None]:
    outcome = row.status
    if _delivery_unknown(row):
        outcome = "unknown"
    elif row.status == "failed" and not is_definite_failure(row):
        outcome = "partial"
    return {
        "dispatch_id": row.id, "domain": row.domain, "ref_id": row.ref_id, "channel": row.channel,
        "attempt": row.attempts, "status": row.status, "outcome": outcome, **_delivery_context(row.request_id),
    }


def deliver_row(db: Commit, row: Delivery, *, cfg: NotifyConfig | None = None,
                bot=None, mailer=None) -> dict[str, str | int | None] | None:
    """Доставить строку журнала, взятую claim(): текст, копия и вложения — из её снимка.
    Первая отправка и ручной повтор идут одним путём. Возвращает поля для лога после коммита,
    если результат относится к действующей попытке."""
    store = notify_store(db)
    conf = cfg or load_config(store)
    telegram = row.channel == "telegram"
    attachments = attachments_of(db, row.telegram_progress.get("media_ids", row.media))
    external_id = None
    smtp_pending = row.smtp_pending
    # Файл может исчезнуть после проверки пути. Один набор частей для письма и счётчика журнала.
    email_parts = _email_parts(attachments) if row.channel == "email" else []

    def confirm(progress: dict) -> None:
        # До следующего запроса сохраняем квитанцию и продлеваем активную попытку.
        with notify_store(db).transaction():
            receipt = Receipt(telegram_progress=progress, sending_at=local_now(),
                              external_id=str(progress["receipts"]["text:0"]),
                              media_count=_telegram_media_count(progress))
            if not store.update_claim(row, receipt):
                raise _ClaimLost

    try:
        external_id = deliver(cfg=conf, channel=row.channel, target=row.target,
                              message=row.message, subject=row.subject, attachments=attachments,
                              cc=tuple(row.cc), bot=bot, mailer=mailer, telegram_progress=row.telegram_progress,
                              email_parts=email_parts,
                              confirm_telegram=confirm if telegram else None, smtp_pending=smtp_pending)
        status, error = "sent", ""
        smtp_pending = []
    except _ClaimLost:
        store.refresh(row)
        return None
    except UnknownDelivery as e:
        status = "failed"
        error = f"{UNKNOWN_PREFIX}: {e}. Проверьте у получателя, прежде чем повторять"
    except PartialMailDelivery as e:
        status, error = "failed", str(e)
        smtp_pending = e.refused
        external_id = e.message_id
    except (TransportError, ValueError) as e:
        status, error = "failed", str(e)

    # claim уже перевёл строку в sending, но сохранил ошибку предыдущей попытки.
    # Отказ повтора ничего не говорит о доставке до потери подтверждения.
    if status == "failed" and row.error.startswith(UNKNOWN_PREFIX) and not error.startswith(UNKNOWN_PREFIX):
        error = f"{UNKNOWN_PREFIX}. Проверьте у получателя, прежде чем повторять. Последний повтор: {error}"

    # Идентификатор первой принятой части остаётся доступен при повторе.
    external_id = row.external_id or external_id or ""
    attempts = (row.attempts or 0) + 1
    if row.group_id is not None:
        store.lock_group(row.group_id)
    result = Outcome(
        external_id=external_id, attempts=attempts, status=status, error=error[:2000],
        smtp_pending=smtp_pending,
        media_count=_telegram_media_count(row.telegram_progress) if telegram else len(email_parts),
    )
    applied = store.update_claim(row, result)
    if applied:
        _release_failed_group(db, row)
    store.flush()
    return _delivery_trace(row) if applied else None


def run_outbox(db: Commit, *, ids: Sequence[int] | None = None,
               cfg: NotifyConfig | None = None, bot=None, mailer=None) -> list[Delivery]:
    """Отправить очередь: строки ids — сразу из запроса, без ids — все queued (фоновая
    доотправка — задача очереди notify_outbox). Состояние sending фиксируем до сети,
    квитанции Telegram — по мере получения, итоговый статус — после доставки."""
    store = notify_store(db)
    rows = store.queued(ids)
    conf = (cfg or load_config(store)) if rows else None
    done: list[Delivery] = []
    for row in rows:
        if claim(db, row.id, QUEUED):
            outcome = deliver_row(db, row, cfg=conf, bot=bot, mailer=mailer)
            db.commit()
            if outcome is not None:
                trace_event("notification_finished", **outcome)
            done.append(row)
    return done


def fail_stale_sending(db: Commit) -> int:
    """Строки, застрявшие в sending (процесс упал посреди доставки): дошло ли сообщение —
    неизвестно. Автоматически не повторяем — дубль службе хуже; помечаем ошибкой, чтобы
    повторить вручную после проверки."""
    expired = notify_store(db).expire(local_now() - STALE_SENDING, UNKNOWN_DELIVERY)
    db.commit()
    for dispatch_id, domain, ref_id, channel, attempt, origin in expired:
        trace_event("notification_lease_expired", dispatch_id=dispatch_id, domain=domain, ref_id=ref_id,
                    channel=channel, attempt=attempt, status="failed", outcome="unknown", **_delivery_context(origin))
    return len(expired)
