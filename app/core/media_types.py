"""Форматы медиа и данные временной загрузки."""

from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXT = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
               "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}

# Видео: те же правила хранения, но свой лимит размера и свой срок хранения.
ALLOWED_VIDEO_EXT = {"mp4": "video/mp4", "m4v": "video/x-m4v", "mov": "video/quicktime",
                     "webm": "video/webm", "mkv": "video/x-matroska", "3gp": "video/3gpp"}

MEDIA_TITLES = {"photo": "фото", "video": "видео"}


@dataclass(frozen=True)
class UploadRef:
    """Загруженный файл во временном каталоге: путь, размер и начало содержимого."""

    filename: str
    tmp_path: Path
    size: int
    head: bytes        # первые SNIFF_BYTES — вход sniff_media
