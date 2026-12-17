"""Используемая часть qrcode 8.3.1."""

from .image.svg import SvgPathImage

def make(data: str, *, image_factory: type[SvgPathImage]) -> SvgPathImage: ...
