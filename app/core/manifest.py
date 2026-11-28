"""Манифест модуля.

Модуль объявляет о себе в одном файле `app/modules/<имя>/manifest.py` (переменная MODULE):
роутеры, ORM-модели, права с ролями по умолчанию, заголовки журнала аудита, домены
уведомлений, пункты меню и экраны «Настроек» (шаг 5.4, дополнение к ADR-0008). Composition root (`bootstrap/modules.py`) находит манифесты и регистрирует их
здесь. Ядро модули не импортирует (R5): оно читает только зарегистрированные описания.

Раньше то же самое правилось вручную в main.py, bootstrap/registry.py, core/permissions.py,
audit_api.py и notify/domain/templates.py.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# роли, получающие право по умолчанию; администратор получает все права всегда
EVERYONE = ("manager", "supervisor", "employee")
SUPERVISOR_UP = ("manager", "supervisor")
MANAGER_UP = ("manager",)
ADMIN_ONLY: tuple[str, ...] = ()


@dataclass(frozen=True)
class Perm:
    """Право каталога «Права доступа»: ключ, раздел, название, роли по умолчанию."""

    key: str
    section: str
    title: str
    roles: tuple[str, ...] = ADMIN_ONLY
    admin_only: bool = False


@dataclass(frozen=True)
class NotifyDomain:
    """Раздел уведомлений: заголовок в настройках, текст по умолчанию, плейсхолдеры."""

    title: str
    template: str
    placeholders: tuple[str, ...]


@dataclass(frozen=True)
class MenuItem:
    """Пункт главного меню: виден, если есть хотя бы одно из прав `perms` (пусто — всем).
    Загрузчик раздела регистрирует файл модуля: `registerModule({views: {<id>: loadX}})`."""

    id: str
    title: str
    order: int
    perms: tuple[str, ...] = ()
    employee_perms: tuple[str, ...] = ()


@dataclass(frozen=True)
class Screen:
    """Экран «Настроек». `perm` — право видимости (None — всем, кто открыл Настройки);
    экраны одной группы идут подряд по `order`; `external` — раздел приложения, который
    открывает пункт. Рендер и иконку регистрирует файл модуля: `registerModule({screens})`."""

    id: str
    title: str
    order: int
    group: str | None = None
    perm: str | None = None
    external: str | None = None


@dataclass(frozen=True)
class JobSpec:
    """Фоновая задача модуля (ADR-0013, §6). ``handler`` — «пакет.модуль:функция», функция
    ``(db, payload) -> None``; ``every_seconds`` — период расписания (None — только по запросу
    ``jobs.enqueue``); ``max_attempts`` — сколько раз пробовать до отказа."""

    name: str
    handler: str
    every_seconds: int | None = None
    max_attempts: int = 3


@dataclass(frozen=True)
class ModuleManifest:
    name: str
    title: str
    order: int                                  # порядок подключения роутеров и строк каталога прав
    # слой зависимостей (ADR-0013, раздел 5): модуль импортирует только модули слоёв ниже;
    # 1 — справочники и сервисы, 2 — базовые предметные, 3–4 — предметные над ними, 5 — настройки.
    # Контракт import-linter по слоям генерирует tools/gen_importlinter.py
    layer: int = 0
    routers: tuple[str, ...] = ()               # «пакет.модуль:атрибут»
    models: tuple[str, ...] = ()                # модули с ORM-моделями
    permissions: tuple[Perm, ...] = ()
    audit_actions: dict[str, str] = field(default_factory=dict)
    notify_domains: dict[str, NotifyDomain] = field(default_factory=dict)
    menu: tuple[MenuItem, ...] = ()
    settings_screens: tuple[Screen, ...] = ()
    # сверки для экрана «Настройки → Обзор»: «пакет.модуль:функция», функция(db) -> список
    # замечаний {"code", "level", "screen", "text"}
    overview_checks: tuple[str, ...] = ()
    # фоновые задачи модуля: их выполняет воркер очереди (модуль jobs), см. JobSpec
    jobs: tuple[JobSpec, ...] = ()


_REGISTERED: list[ModuleManifest] = []


def register(manifests: list[ModuleManifest]) -> None:
    """Зарегистрировать манифесты (вызывает bootstrap). Идемпотентно."""
    _REGISTERED[:] = sorted(manifests, key=lambda m: (m.order, m.name))


def registered() -> list[ModuleManifest]:
    return list(_REGISTERED)


_OVERVIEW_CHECKS: list = []


def set_overview_checks(checks: list) -> None:
    """Функции сверок из манифестов, в порядке модулей (вызывает bootstrap)."""
    _OVERVIEW_CHECKS[:] = checks


def overview_checks(db) -> list[dict]:
    """Замечания всех модулей для экрана «Настройки → Обзор»."""
    return [item for check in _OVERVIEW_CHECKS for item in check(db)]


def audit_titles() -> dict[str, str]:
    return {k: v for m in _REGISTERED for k, v in m.audit_actions.items()}


def notify_domains() -> dict[str, NotifyDomain]:
    return {k: v for m in _REGISTERED for k, v in m.notify_domains.items()}


def ui_for(perms: set[str], *, has_employee: bool = False) -> dict[str, list[dict]]:
    """Меню и экраны «Настроек», которые видит обладатель прав `perms` (для /api/auth/me)."""
    menu = sorted((i for m in _REGISTERED for i in m.menu), key=lambda i: i.order)
    screens = sorted((s for m in _REGISTERED for s in m.settings_screens), key=lambda s: s.order)
    def visible(i: MenuItem) -> bool:
        matched = perms & set(i.perms)
        return not i.perms or bool(matched - set(i.employee_perms)) or (has_employee and bool(matched))
    menu_rows = []
    for item in menu:
        if visible(item):
            row = asdict(item)
            row.pop("employee_perms")
            menu_rows.append(row)
    return {"menu": menu_rows,
            "settings_screens": [asdict(s) for s in screens if s.perm is None or s.perm in perms]}


# Ядро — тоже «модуль» со своими роутерами, моделями и правом: core/manifest описывает его сам.
CORE = ModuleManifest(
    name="core", title="Ядро", order=1000,
    routers=("app.core.media_api:router",),
    models=("app.core.identity", "app.core.audit", "app.core.media", "app.core.settings_store"),
    permissions=(Perm("media.delete_any", "Фото и видео", "Удалить чужое фото или видео", SUPERVISOR_UP),),
    # чистка медиа по сроку хранения: раз в сутки
    jobs=(JobSpec("media_cleanup", "app.core.media:media_cleanup_job", every_seconds=24 * 3600),),
)
