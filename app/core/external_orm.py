"""Колонки и поиск записей по внешнему идентификатору."""

from sqlalchemy import String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .external import ExternalRef


class ExternalRefColumns:
    """Три колонки внешнего идентификатора; уникальный индекс по ним объявляет сама таблица."""

    ext_system: Mapped[str] = mapped_column(String(24), default="", server_default="")
    ext_instance: Mapped[str] = mapped_column(String(40), default="", server_default="")
    ext_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


def find_external[T: ExternalRefColumns](db: Session, model: type[T], ref: ExternalRef) -> T | None:
    """Запись с таким внешним идентификатором (не больше одной: тройка уникальна)."""
    return db.scalar(select(model).where(model.ext_system == ref.system, model.ext_instance == ref.instance,
                                         model.ext_id == ref.id))
