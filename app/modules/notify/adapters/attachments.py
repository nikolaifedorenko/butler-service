"""Поиск вложений и чтение содержимого для письма."""
from collections.abc import Sequence
from pathlib import Path

from app.core.media import ALLOWED_EXT, ALLOWED_VIDEO_EXT, BASE_DIR

from ..ports.delivery import Attachment
from ..ports.outbox import PhotoInfo


def attachment(photo: PhotoInfo) -> Attachment | None:
    path = BASE_DIR / photo.path
    if not path.is_file():
        return None
    ext = path.suffix.lower().lstrip(".")
    mime = ALLOWED_EXT.get(ext) or ALLOWED_VIDEO_EXT.get(ext) or "application/octet-stream"
    return Attachment(name=photo.filename or path.name, path=path, mime=mime, photo_id=photo.id)


def email_parts(attachments: Sequence[Attachment]) -> list[tuple[str, bytes, str]]:
    """Письмо собирается целиком в памяти (base64) — читаем файлы только здесь; пропавший
    после выборки файл пропускаем, как и раньше."""
    out = []
    for a in attachments:
        try:
            out.append((a.name, Path(a.path).read_bytes(), a.mime))
        except OSError:
            continue
    return out
