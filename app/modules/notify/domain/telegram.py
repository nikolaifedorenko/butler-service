"""Разрешённые события Telegram. Текст переписки в каталог не попадает."""
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PrivateStart:
    chat_id: int
    token: str = field(repr=False)


@dataclass(frozen=True)
class Group:
    chat_id: int
    kind: str
    title: str
    username: str
    timestamp: int
    available: bool | None


def parse_update(update: object) -> Group | PrivateStart | None:
    active: bool | None
    match update:
        case {"message": {"chat": {"type": "private", "id": int(cid)},
                          "from": {"id": int(sender)}, "text": str(text)}}:
            command = re.fullmatch(r"/start ([A-Za-z0-9_-]{1,64})", text)
            if command and type(cid) is int and type(sender) is int and 0 < cid == sender < 2**52:
                return PrivateStart(cid, command[1])
            return None
        case {"my_chat_member": {"new_chat_member": {"status": str(status)} as member} as event}:
            active = status in {"member", "administrator", "creator"} or (
                status == "restricted" and member.get("is_member") is True)
        case {"message": event} | {"channel_post": event}:
            active = None
        case _:
            return None

    match event:
        case {"chat": {"type": ("group" | "supergroup" | "channel") as kind,
                       "id": int(cid)} as chat, "date": int(timestamp)} if -2**52 < cid < 0 and 0 < timestamp < 2**40:
            title = event.get("new_chat_title", chat.get("title", ""))
            username = chat.get("username", "")
            if isinstance(title, str) and isinstance(username, str) and "\x00" not in title + username:
                return Group(cid, kind, title[:255], username[:120], timestamp, active)
    return None
