"""API экрана «Настройки → Чаты и Почта»: /api/notify/*.

Параметры доставки, проверки бота и почты, шаблоны сообщений и общий журнал отправок.
Настройки общие для приложения; разделы подключаются к доставке со своими шаблонами.

Права: ``settings.edit``. Параметры меняет лично администратор с кодом приложения. Каталог чатов доступен и с правом
``night.edit``: по нему закрепляют чаты за службами ночного обхода.
Правила — в ``application/settings.py``.
"""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import settings as runtime
from app.core.db import get_db
from app.core.errors import Forbidden, Rejected
from app.core.permissions import require_perm
from app.modules.exchange.application.tables import CSV_MEDIA_TYPE, attachment

from ..application import chats, checks, settings
from ..application.dispatch import notify_store
from ..domain.telegram import parse_update
from .schemas import (
    BotCheckedOut,
    ChatsOut,
    ChatsRefreshedOut,
    ConfigIn,
    ConfigOut,
    ConfigSavedOut,
    DispatchResentOut,
    EmailSentOut,
    EmailTestIn,
    MessageSentOut,
    TelegramCheckIn,
    TelegramTestIn,
    TemplateIn,
    TemplatePreviewOut,
    TemplateSavedOut,
    TemplatesOut,
)

router = APIRouter(prefix="/api/notify", tags=["notify"])

EDIT = require_perm("settings.edit")


def overview_checks(db: Session) -> list[dict]:
    return checks.overview_checks(notify_store(db))


async def telegram_update(request: Request) -> dict:
    """До чтения содержимого проверить единственный заголовок Telegram."""
    expected = runtime.telegram_webhook_secret.get_secret_value()
    supplied = request.headers.getlist("x-telegram-bot-api-secret-token")
    if not expected or len(supplied) != 1 or not secrets.compare_digest(expected.encode(), supplied[0].encode()):
        raise Forbidden("Доступ запрещён")
    try:
        update = await request.json()
    except (ValueError, RecursionError) as exc:
        raise Rejected("Некорректный JSON") from exc
    if not isinstance(update, dict) or type(update.get("update_id")) is not int or not 0 <= update["update_id"] < 2**52:
        raise Rejected("Некорректный номер события")
    return update


@router.post(
    "/telegram/webhook", status_code=204, response_class=Response,
    responses={400: {"description": "Некорректный JSON или update_id"},
               403: {"description": "Нет действующего секрета Webhook"}},
    openapi_extra={
        "parameters": [{"name": "X-Telegram-Bot-Api-Secret-Token", "in": "header", "required": True,
                        "schema": {"type": "string", "writeOnly": True}}],
        "requestBody": {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "required": ["update_id"], "additionalProperties": True,
            "properties": {"update_id": {"type": "integer", "minimum": 0, "exclusiveMaximum": 2**52}},
            "description": "Telegram Update. Обрабатываются message, channel_post и my_chat_member.",
            "externalDocs": {"url": "https://core.telegram.org/bots/api#update"},
        }}}},
    },
)
def webhook(update: dict = Depends(telegram_update), db: Session = Depends(get_db)) -> Response:
    """Событие Telegram с заголовком X-Telegram-Bot-Api-Secret-Token."""
    event = parse_update(update)
    if event is not None:
        chats.receive(db, update["update_id"], event)
    return Response(status_code=204)


@router.get("/config", response_model=ConfigOut)
def get_config(principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Параметры доставки (секреты маскированы), готовность каналов и каталог чатов."""
    return settings.config_view(db)


@router.put("/config", response_model=ConfigSavedOut)
def put_config(payload: ConfigIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Сохранить параметры доставки от имени администратора с новым кодом приложения."""
    values = payload.model_dump(exclude={"code"}, exclude_none=True)
    return settings.save(db, principal, values, code=payload.code)


@router.post("/telegram/check", response_model=BotCheckedOut)
def telegram_check(payload: TelegramCheckIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Проверить токен бота (можно ещё не сохранённый) и увидеть имя бота."""
    return {"bot": settings.check_bot(db, principal, payload.token)}


@router.post("/telegram/chats", response_model=ChatsRefreshedOut)
def telegram_chats(principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Обновить общий каталог чатов."""
    return settings.refresh_chat_catalog(db, principal)


@router.get("/chats", response_model=ChatsOut)
def get_chats(principal: Principal = Depends(require_perm("settings.edit", "night.edit")),
              db: Session = Depends(get_db)):
    """Каталог чатов для карточки службы: какие чаты найдены и кем уже используются."""
    return {"chats": settings.list_chats(db)}


@router.post("/telegram/test", response_model=MessageSentOut)
def telegram_test(payload: TelegramTestIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Тестовое сообщение в выбранный чат."""
    return {"message_id": settings.send_test_message(db, principal, payload.chat_id, payload.text)}


@router.post("/email/test", response_model=EmailSentOut)
def email_test(payload: EmailTestIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Тестовое письмо."""
    return {"message_id": settings.send_test_email(db, principal, payload.to, payload.subject)}


@router.get("/dispatches/export.csv", response_class=Response)
def export_dispatches_csv(domain: str = "", limit: int = 2000, principal: Principal = Depends(EDIT),
                          db: Session = Depends(get_db)):
    """Общий журнал отправок в CSV — всех разделов или одного (domain)."""
    return Response(content=settings.export_csv(db, domain, limit), media_type=CSV_MEDIA_TYPE,
                    headers=attachment("notify-dispatches.csv"))


@router.post("/dispatches/{dispatch_id}/resend", response_model=DispatchResentOut)
def resend_dispatch(dispatch_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Повторить неудачную доставку тем же текстом и составом."""
    return {"dispatch": settings.resend(db, principal, dispatch_id)}


@router.get("/templates", response_model=TemplatesOut)
def get_templates(principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Шаблоны сообщений по разделам."""
    return {"templates": settings.templates_payload(db)}


@router.put("/templates/{domain}", response_model=TemplateSavedOut)
def put_template(domain: str, payload: TemplateIn, principal: Principal = Depends(EDIT),
                 db: Session = Depends(get_db)):
    """Сохранить шаблон раздела; пустой текст возвращает вариант по умолчанию."""
    return settings.save_template_text(db, principal, domain, payload.text)


@router.post("/templates/{domain}/preview", response_model=TemplatePreviewOut)
def preview_template(domain: str, payload: TemplateIn, principal: Principal = Depends(EDIT)):
    """Предпросмотр шаблона на образцовых данных."""
    return {"text": settings.preview_template(domain, payload.text)}
