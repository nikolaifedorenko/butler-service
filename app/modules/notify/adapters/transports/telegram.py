"""Транспорт Telegram Bot API.

Методы, которые нужны приложению:
  * ``getMe``      — проверка токена («Проверить бота» в настройках);
  * ``getUpdates`` — общий каталог чатов: бота добавляют в группы служб, и чаты
                     появляются здесь (закрепление за службой — в её карточке);
  * ``sendMessage``/``sendPhoto``/``sendVideo``/``sendDocument`` — доставка.

Адрес Bot API настраивается (``notify_telegram_api``) — в домене MS Exchange выход
в интернет обычно идёт через корпоративный прокси. Токен в сообщениях об ошибках
и в журнале не печатается: TransportError несёт только причину.

``getUpdates`` намеренно вызывается БЕЗ offset: приложение не обрабатывает команды
бота, а каталог чатов собирается из последних обновлений (Telegram хранит их сутки).
Подтверждение offset'ом «съело» бы обновления, которые могут понадобиться позже.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

from ...ports.transports import TransportError, UnknownDelivery

# (url, payload, files, timeout) → ответ Bot API как dict
Sender = Callable[[str, dict | None, dict | None, float], dict]
TELEGRAM_TEXT_LIMIT = 4096


def text_chunks(text: str) -> Iterator[str]:
    # Считаем UTF-16 единицы, чтобы эмодзи не вывели часть за предел Bot API.
    start = units = 0
    for index, char in enumerate(text):
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > TELEGRAM_TEXT_LIMIT:
            yield text[start:index]
            start = index
            units = 0
        units += width
    yield text[start:]


def http_sender(url: str, payload: dict | None, files: dict | None, timeout: float) -> dict:
    """Отправитель по умолчанию: httpx (обязательная зависимость проекта).

    Отправитель отвечает ТОЛЬКО за доставку запроса и разбор JSON: проверку
    ``ok``/``error_code`` делает TelegramBot.call(), иначе подмена отправителя
    в тестах обходила бы обработку ошибок Bot API. Отсутствие httpx (старое venv)
    превращается в TransportError с инструкцией, а не в 500 на экране настроек.
    """
    try:
        import httpx
    except ImportError as e:
        # httpx — обязательная зависимость, но неполное окружение может пакета не иметь:
        # тогда здесь был бы ModuleNotFoundError и «Internal Server Error» в интерфейсе.
        # Отдаём понятную инструкцию вместо 500.
        raise TransportError(
            "Не установлена зависимость httpx (транспорт Telegram). "
            "Обновите зависимости: uv sync") from e

    try:
        if files:
            r = httpx.post(url, data=payload or {}, files=files, timeout=timeout)
        else:
            r = httpx.post(url, json=payload or {}, timeout=timeout)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol) as e:
        raise TransportError(f"Telegram недоступен: {type(e).__name__}") from e
    except httpx.HTTPError as e:
        raise UnknownDelivery(f"Telegram недоступен: {type(e).__name__}") from e
    try:
        return r.json()
    except ValueError as e:
        raise UnknownDelivery(f"Telegram ответил не-JSON (HTTP {r.status_code})") from e


def _friendly(description: str, code) -> str:
    """Текст ошибки для пользователя: токен не показываем, причину объясняем."""
    d = (description or "").lower()
    if "unauthorized" in d or code == 401:
        return "Telegram отклонил токен бота (401 Unauthorized)"
    if "chat not found" in d or code == 400 and "chat" in d:
        return "Чат не найден: бот не добавлен в группу или не получил в ней ни одного сообщения"
    if "bot was blocked" in d or "user is deactivated" in d:
        return "Получатель заблокировал бота"
    if "too large" in d or "file is too big" in d:
        return "Файл больше лимита Telegram (50 МБ)"
    if description:
        return f"Telegram: {description[:200]}"
    return f"Telegram вернул ошибку (код {code})"


class TelegramBot:
    """Клиент Bot API: токен + необязательный свой отправитель (для тестов)."""

    def __init__(self, token: str, api_base: str = "https://api.telegram.org",
                 timeout: float = 20.0, sender: Sender | None = None):
        if not (token or "").strip():
            raise TransportError("Токен бота Telegram не задан (Настройки → Чаты и Почта)")
        self.token = token.strip()
        self.api_base = (api_base or "https://api.telegram.org").rstrip("/")
        self.timeout = float(timeout or 20)
        self._sender = sender or http_sender

    def call(self, method: str, payload: dict | None = None,
             files: dict | None = None) -> dict:
        """Вызвать метод Bot API и проверить ответ. Токен в ошибку не попадает."""
        url = f"{self.api_base}/bot{self.token}/{method}"
        data = self._sender(url, payload, files, self.timeout)
        if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
            raise UnknownDelivery("Telegram вернул неполный ответ")
        if not data["ok"]:
            # Отказ уже подтверждён. Некорректное описание от прокси не должно
            # оставить доставку в sending до истечения срока попытки.
            description = data.get("description")
            raise TransportError(_friendly(description if isinstance(description, str) else "",
                                           data.get("error_code", "—")))
        return data

    # ── проверка и каталог ──
    def get_me(self) -> dict:
        """Кто такой бот: username нужен, чтобы понять «тот ли бот добавлен в группы»."""
        return self.call("getMe").get("result") or {}

    def get_updates(self, limit: int = 100) -> list[dict]:
        return self.call("getUpdates", {"limit": limit, "allowed_updates": []}).get("result") or []

    # ── доставка ──
    def send_message(self, chat_id: int, text: str) -> int:
        result = self.call("sendMessage", {"chat_id": chat_id, "text": text,
                                           "disable_web_page_preview": True})
        return _message_id(result)

    def send_media_part(self, chat_id: int, name: str, path: Path, mime: str) -> int | None:
        """Отправить файл потоком с диска. None означает, что файл исчез до открытия."""
        method, field = _media_method(mime)
        try:
            fh = path.open("rb")
        except FileNotFoundError:
            return None
        with fh:
            result = self.call(method, {"chat_id": chat_id}, files={field: (name, fh, mime)})
        return _message_id(result)


def _message_id(response: dict) -> int:
    result = response.get("result")
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if type(message_id) is not int or message_id <= 0:
        raise UnknownDelivery("Telegram не вернул идентификатор отправленного сообщения")
    return message_id


def _media_method(mime: str) -> tuple[str, str]:
    mime = (mime or "").lower()
    if mime.startswith("video/"):
        return "sendVideo", "video"
    if mime.startswith("image/"):
        return "sendPhoto", "photo"
    return "sendDocument", "document"
