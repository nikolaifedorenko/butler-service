"""Архитектурные тесты ВСЕХ модулей (EXECUTION-SPEC-v2, DoD фазы 9/C7):
структура 5 слоёв, правила §3 (R1 изоляция домена, направления слоёв),
R6 (кросс-модульные FK строкой; relationship — только внутри модуля или
на core; кросс-модульных связей нет — allowlist пуст с 20.10.2026) и публичная граница notify (R4).

Проверки охватывают все модули из манифестов и core. Законы расчётного движка v7.1 (чистота домена,
независимость конвейеров, размер файлов) — в tests/engine/test_architecture.py;
они строже этих и остаются там (спецификация docs/09-timesheet-calculation-v7-1.md, 13 п.5).

Проверяются AST'ом — без запуска приложения.
"""
from __future__ import annotations

import ast
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
# модули — по манифестам (ADR-0012): новый модуль попадает в проверки без правки этого файла
MODULES = tuple(sorted(p.parent.name for p in (ROOT / "app" / "modules").glob("*/manifest.py")))
LAYERS = ("domain", "application", "ports", "adapters", "interface")

# stdlib-корни, разрешённые домену/портам (sqlalchemy/fastapi/httpx/smtplib —
# только в адаптерах и выше)
# hmac.compare_digest сравнивает токены без генерации случайных данных.
STDLIB_OK = {"__future__", "dataclasses", "datetime", "hmac", "itertools", "json", "re", "types",
             "typing", "unicodedata", "collections", "zoneinfo"}

# R6: кросс-модульных relationship() больше нет.
# Допустимы: связи внутри своего unit (модуль; для core — весь core как одна
# инфраструктурная единица) и связи модуль → core (core импортируется всеми
# легально; R5 ограничивает лишь обратное направление). Список ниже ПУСТ и
# обязан таким оставаться: новая кросс-модульная связь падает тестом.
CROSS_RELATIONSHIPS: dict[tuple[str, str], str] = {}


def _mod_root(name: str) -> pathlib.Path:
    return ROOT / "app" / "modules" / name


def _py_files(root: pathlib.Path) -> list[pathlib.Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _module_of(path: pathlib.Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def _resolve(node: ast.ImportFrom, module: str) -> str:
    if node.level == 0:
        return node.module or ""
    parts = module.split(".")[:-1]
    if node.level > 1:
        parts = parts[: -(node.level - 1)]
    return ".".join(parts + ([node.module] if node.module else []))


def _imports(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append(_resolve(node, _module_of(path)))
    return out


# ── структура: 5 слоёв у каждого модуля (§1: имена слоёв обязательны) ────────

@pytest.mark.parametrize("mod", MODULES)
def test_module_has_five_layers_with_inits(mod):
    root = _mod_root(mod)
    for layer in LAYERS:
        assert (root / layer).is_dir(), f"{mod}: нет слоя {layer}/"
        assert (root / layer / "__init__.py").is_file(), f"{mod}: нет {layer}/__init__.py"
    assert (root / "__init__.py").is_file(), f"{mod}: нет публичной границы"


# ── §3/R1: чистота домена и портов ───────────────────────────────────────────

@pytest.mark.parametrize("mod", MODULES)
def test_domain_is_pure(mod):
    """domain/: stdlib (+ app.core.errors по §3) и свой домен; без I/O,
    без системного времени, без вышележащих слоёв."""
    offenders = []
    own = f"app.modules.{mod}.domain"
    for path in _py_files(_mod_root(mod) / "domain"):
        for imp in _imports(path):
            root = imp.split(".")[0]
            ok = root in STDLIB_OK or imp.startswith(own) or imp == "app.core.errors"
            if not ok:
                offenders.append((str(path), imp))
            if any(part in imp.split(".") for part in
                   ("application", "adapters", "interface", "ports")):
                offenders.append((str(path), imp))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if name in ("now", "today", "print", "input", "open"):
                    offenders.append((str(path), name))
    assert offenders == []


@pytest.mark.parametrize("mod", MODULES)
def test_ports_import_only_stdlib_domain_core(mod):
    offenders = []
    for path in _py_files(_mod_root(mod) / "ports"):
        for imp in _import_paths(path.read_text(encoding="utf-8"), _module_of(path)):
            root = imp.split(".")[0]
            # Вес категории в изменяемой строке фонда передаётся без округления до float.
            weight = imp == "decimal.Decimal" and path == _mod_root("fund") / "ports" / "drafts.py"
            # Порт описывает время жизни транзакции, не создавая её в домене.
            ok = (weight or root in STDLIB_OK or imp == "contextlib.AbstractContextManager" or imp.startswith("app.core")
                  or imp.startswith(f"app.modules.{mod}.domain")
                  or imp.startswith(f"app.modules.{mod}.ports"))
            if not ok:
                offenders.append((str(path), imp))
    assert offenders == []


# ── §3: направления между слоями ─────────────────────────────────────────────

@pytest.mark.parametrize("mod", MODULES)
def test_application_does_not_import_interface(mod):
    offenders = []
    for path in _py_files(_mod_root(mod) / "application"):
        for imp in _imports(path):
            if "interface" in imp.split("."):
                offenders.append((str(path), imp))
    assert offenders == []


@pytest.mark.parametrize("mod", MODULES)
def test_adapters_do_not_import_own_interface(mod):
    """Кросс-модульные interface-импорты запрещают private-контракты lint-imports;
    здесь — закон своего модуля."""
    own = f"app.modules.{mod}.interface"
    offenders = []
    for path in _py_files(_mod_root(mod) / "adapters"):
        for imp in _imports(path):
            if imp.startswith(own):
                offenders.append((str(path), imp))
    assert offenders == []


@pytest.mark.parametrize("mod", MODULES)
def test_adapters_do_not_import_own_application(mod):
    """Кросс-модульный импорт чужого application из adapters — R3-легально
    (публичная граница); этот тест проверяет импорты внутри своего модуля."""
    own = f"app.modules.{mod}.application"
    offenders = []
    for path in _py_files(_mod_root(mod) / "adapters"):
        for imp in _imports(path):
            if imp.startswith(own):
                offenders.append((str(path), imp))
    assert offenders == []


@pytest.mark.parametrize("mod", MODULES)
def test_domain_and_ports_do_not_import_adapters(mod):
    offenders = []
    for layer in ("domain", "ports"):
        for path in _py_files(_mod_root(mod) / layer):
            for imp in _imports(path):
                if "adapters" in imp.split("."):
                    offenders.append((str(path), imp))
    assert offenders == []


# ── R6: модели — кросс-модульные FK строкой, relationship по allowlist ───────

def _unit_of(path: pathlib.Path) -> str:
    parts = path.relative_to(ROOT).parts
    if parts[1] == "core":
        return "core"
    return parts[2]  # app/modules/<mod>/...


def _orm_files() -> dict[pathlib.Path, ast.Module]:
    manifests = [ROOT / "app/core/manifest.py", *[_mod_root(name) / "manifest.py" for name in MODULES]]
    result: dict[pathlib.Path, ast.Module] = {}
    for path in manifests:
        manifest = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(manifest):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", None) != "ModuleManifest":
                continue
            for keyword in node.keywords:
                if keyword.arg == "models":
                    for module in ast.literal_eval(keyword.value):
                        model = ROOT.joinpath(*module.split(".")).with_suffix(".py")
                        result[model] = ast.parse(model.read_text(encoding="utf-8"))
    return result


def _relationship_target(annotation: ast.expr) -> str:
    match annotation:
        case ast.Subscript(value=ast.Name(id="Mapped" | "list" | "set" | "Optional"), slice=inner):
            return _relationship_target(inner)
        case ast.BinOp(left=inner, op=ast.BitOr(), right=ast.Constant(value=None)):
            return _relationship_target(inner)
        case ast.BinOp(left=ast.Constant(value=None), op=ast.BitOr(), right=inner):
            return _relationship_target(inner)
        case ast.Constant(value=str() as target):
            return target
        case _:
            return ast.unparse(annotation)


@pytest.mark.parametrize("annotation", ["Mapped[Other | None]", "Mapped[None | Other]", "Mapped[list['Other']]"])
def test_r6_relationship_target_supports_python315_annotations(annotation):
    assert _relationship_target(ast.parse(annotation, mode="eval").body) == "Other"


def test_r6_fk_are_strings_and_relationships_allowlisted():
    found_cross: dict[tuple[str, str], str] = {}
    # классы unit'а: core — все core-файлы (одна инфраструктурная единица),
    # модуль — его orm; цели «свой unit» и «core» легальны для всех
    unit_classes: dict[str, set] = {}
    orm_files = _orm_files()
    for path, tree in orm_files.items():
        unit_classes.setdefault(_unit_of(path), set()).update(
            n.name for n in tree.body if isinstance(n, ast.ClassDef))
    core_classes = unit_classes.get("core", set())
    for path, tree in orm_files.items():
        unit = _unit_of(path)
        local = unit_classes[unit] | core_classes
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name == "ForeignKey":
                    assert node.args and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str), \
                        f"{path.relative_to(ROOT)}: ForeignKey не строкой: {ast.dump(node)[:120]}"
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for st in cls.body:
                if not (isinstance(st, ast.AnnAssign) and isinstance(st.value, ast.Call)):
                    continue
                fname = getattr(st.value.func, "id", None) or getattr(st.value.func, "attr", None)
                if fname != "relationship":
                    continue
                target = _relationship_target(st.annotation)
                if target in local:
                    continue
                found_cross[(unit, f"{cls.name}.{st.target.id}")] = target
    assert found_cross == CROSS_RELATIONSHIPS, (
        "появились кросс-модульные relationship (R6 закрыт батчем 20.10.2026 — "
        f"список обязан быть пустым): {found_cross}")


def test_family_does_not_import_the_public_profile_writer():
    family = _mod_root("guests") / "application" / "family.py"
    assert "app.modules.guests.application.guests" not in _imports(family)


# ── R4: публичная граница notify сохраняет поверхность бывшей app/notify ─────

def test_notify_public_init_keeps_legacy_surface():
    import app.modules.notify as notify

    expected = {"DEFAULT_TEMPLATES", "DOMAIN_TITLES", "NOTIFY_KEYS", "PLACEHOLDERS",
                "NotifyConfig", "load_config", "mask_secret", "public_config",
                "render_template", "save_config", "template_of"}
    assert set(notify.__all__) == expected
    for name in expected:
        assert getattr(notify, name, None) is not None, name


# ── DoD «TZ/now — только core/time.py»: системное время в модулях запрещено ──

# Единственное разрешённое чтение системного времени в модулях: now_utc() —
# composition-параметр движка (§5.1/F-15: `now` снимается здесь и передаётся
# в use case'ы параметром). Всё остальное — local_date()/now_local()/utc_to_local()
# из app.core.time (TZ объекта из APP_TZ, а не TZ сервера).
SYSTEM_TIME_ALLOWLIST = {
    "app/modules/timesheet/application/engine_common.py": {"now"},
}


@pytest.mark.parametrize("mod", MODULES)
def test_no_system_time_reads_in_modules(mod):
    offenders = []
    for path in _py_files(_mod_root(mod)):
        allowed = SYSTEM_TIME_ALLOWLIST.get(path.relative_to(ROOT).as_posix(), set())
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in ("now", "today") \
                    and node.func.attr not in allowed:
                offenders.append((path.relative_to(ROOT).as_posix(), node.func.attr,
                                  node.lineno))
    assert offenders == [], (
        "системное время мимо core/time (долг №3 закрыт 20.10.2026 — не открывать): "
        f"{offenders}")


# ── ADR-0012: каждый модуль описан манифестом, и регистрация берёт всё из него ──

def test_every_module_has_manifest_and_registers_itself():
    from app.bootstrap import modules, registry
    from app.core import manifest
    from app.core.permissions import ALL_KEYS

    registry.wire()

    packages = {p.name for p in (ROOT / "app" / "modules").iterdir()
                if p.is_dir() and (p / "__init__.py").exists()}
    assert set(MODULES) == packages, "у модуля нет manifest.py"
    found = modules.discover()
    assert {m.name for m in found} == packages | {"core"}
    keys = [p.key for m in found for p in m.permissions]
    assert len(keys) == len(set(keys)), "одно право объявлено двумя модулями"
    assert keys == ALL_KEYS and manifest.registered() == found


def test_menu_and_settings_screens_match_frontend():
    """Шаг 5.4: пункты меню и экраны Настроек объявлены в манифестах. Их права есть в каталоге,
    id не повторяются, экраны одной группы идут подряд, и у каждого пункта есть регистрация
    во фронтенде (registerModule) — иначе пункт открыл бы заглушку «Раздел не найден»."""
    import itertools

    from app.bootstrap import registry
    from app.core import manifest
    from app.core.permissions import ALL_KEYS

    registry.wire()
    ui = manifest.ui_for(set(ALL_KEYS))
    menu, screens = ui["menu"], ui["settings_screens"]
    used = {p for i in menu for p in i["perms"]} | {s["perm"] for s in screens if s["perm"]}
    assert used <= set(ALL_KEYS), used - set(ALL_KEYS)
    groups = [g for g, _ in itertools.groupby(s["group"] for s in screens)]
    assert len(groups) == len(set(groups)), f"группа экранов разорвана: {groups}"
    js = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "static" / "js").rglob("*.js"))
    calls = "".join(re.findall(r"registerModule\(\{.*?\}\);", js, re.S))
    for kind, items in (("views", menu), ("screens", screens)):
        ids = [i["id"] for i in items]
        assert len(ids) == len(set(ids)), f"{kind}: повтор id"
        missing = [i for i in ids if not re.search(rf"\b{i}\s*:", calls)]
        assert not missing, f"{kind} без registerModule во фронтенде: {missing}"


# ── Шахматка: фонд читается только через FundTimeline (stays-fund-versions §3.3) ──

FUND_READERS = {"application/fund_versions.py", "application/fund_drafts.py", "application/fund_xlsx.py",
                "adapters/orm.py"}
# имя модели целиком: select(UnitFlag) / select(UnitState) — не нарушение
FUND_DIRECT = (r"select\(Unit\b", r"select\(Category\b", r"db\.get\(Unit\b", r"db\.get\(Category\b",
               r"\bUnit\.label\b", r"\bCategory\.code\b")


def test_stays_reads_fund_only_via_timeline():
    """Постоянные строки категорий и объектов держат только id: свойства — в снимках версий,
    читать их можно лишь через fund_versions (писать — через fund_drafts)."""
    root = _mod_root("stays")
    offenders = []
    for path in _py_files(root):
        rel = path.relative_to(root).as_posix()
        if rel in FUND_READERS:
            continue
        src = path.read_text(encoding="utf-8")
        offenders += [(rel, pat) for pat in FUND_DIRECT if re.search(pat, src)]
    assert offenders == [], f"фонд мимо FundTimeline: {offenders}"


def _import_paths(source: str, module: str) -> list[str]:
    """Полный путь до импортируемого имени, включая локальные и относительные импорты."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.extend(item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve(node, module)
            names.extend(f"{base}.{item.name}" for item in node.names)
    return names


def _storage_imports(names: list[str]) -> set[str]:
    found = set()
    for name in names:
        if name == "sqlalchemy.orm.Session":
            found.add("Session")
        elif name.split(".")[0] == "sqlalchemy":
            found.add("SQLAlchemy")
        elif ".adapters.orm." in f".{name}." or any(
                f"{name}.".startswith(f"app.modules.{mod}.models.") for mod in MODULES):
            found.add("ORM")
    return found


def test_storage_imports_detect_public_model_exports():
    for mod in MODULES:
        assert _storage_imports([f"app.modules.{mod}.models.Employee"]) == {"ORM"}
        assert not _storage_imports([f"app.modules.{mod}.models_extra"])


def test_import_paths_resolve_local_and_relative_aliases():
    source = """
from ..adapters import orm as models
from sqlalchemy.orm import Session as DB
def read():
    from ...people import application as people
    import sqlalchemy as sa
"""
    paths = _import_paths(source, "app.modules.stays.application.operation")
    assert "app.modules.people.application" in paths
    assert _storage_imports(paths) == {"ORM", "Session", "SQLAlchemy"}


@pytest.mark.parametrize("mod", MODULES)
def test_application_storage_dependencies(mod):
    root = _mod_root(mod) / "application"
    dependencies = {
        path.relative_to(root).with_suffix("").as_posix():
        _storage_imports(_import_paths(path.read_text(encoding="utf-8"), _module_of(path)))
        for path in _py_files(root)
    }
    assert not {path: kinds for path, kinds in dependencies.items() if kinds}, mod


# ── слои и циклы между модулями (ADR-0013, раздел 5) ───────────────────────────
def _module_imports() -> dict[str, set[str]]:
    """Модуль → модули, которые он импортирует (любые импорты, в том числе внутри функций)."""
    graph: dict[str, set[str]] = {m: set() for m in MODULES}
    for mod in MODULES:
        for path in (ROOT / "app" / "modules" / mod).rglob("*.py"):
            for name in _import_paths(path.read_text(encoding="utf-8"), _module_of(path)):
                parts = name.split(".")
                if parts[:2] == ["app", "modules"] and len(parts) > 2 and parts[2] != mod:
                    graph[mod].add(parts[2])
    return graph


def test_no_import_cycles_between_modules():
    graph = _module_imports()
    state: dict[str, int] = {}          # 1 — в обходе, 2 — пройден

    def visit(mod: str, trail: list[str]) -> list[str] | None:
        state[mod] = 1
        for dep in sorted(graph[mod]):
            if state.get(dep) == 1:
                return [*trail[trail.index(dep):], dep] if dep in trail else [mod, dep]
            if dep not in state:
                found = visit(dep, [*trail, dep])
                if found:
                    return found
        state[mod] = 2
        return None

    for mod in MODULES:
        if mod not in state:
            cycle = visit(mod, [mod])
            assert cycle is None, "цикл импортов между модулями: " + " → ".join(cycle)


def test_modules_import_only_lower_layers():
    """Слой модуля — поле layer манифеста: импортировать можно только модули слоёв ниже."""
    from app.bootstrap import modules as registry

    layer = {m.name: m.layer for m in registry.discover() if m.name in MODULES}
    assert all(layer[m] >= 1 for m in MODULES), {m: layer[m] for m in MODULES if layer[m] < 1}
    bad = [(mod, dep) for mod, deps in _module_imports().items() for dep in sorted(deps)
           if layer[dep] >= layer[mod]]
    assert bad == [], "импорт не вниз по слоям: " + ", ".join(f"{a} → {b}" for a, b in bad)


def test_day_board_reads_via_port():
    """Табло не может вернуть себе модели через каталог или общий контекст размещения."""
    path = _mod_root("board") / "application" / "boards.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters." in name
                or name.startswith("app.modules.stays.application.context.")]
    assert "app.modules.board.ports.day.DayReader" in imports


@pytest.mark.parametrize(("module", "scenario"), [
    ("employees", "directory"),
    ("employees", "lifecycle"),
    ("people", "employment"),
])
def test_employee_operations_use_ports(module, scenario):
    """Не возвращать в кадровые операции ORM через публичные каталоги, доступ и аудит."""
    path = _mod_root(module) / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    models = ("Department", "EmergencyContact", "Employee", "EmploymentPeriod", "PositionHistory", "Subdivision")
    forbidden = ("app.core.db", "app.core.identity", "app.core.sessions", "app.core.audit", "app.core.auth_guards",
                 "app.modules.people.models", "app.modules.timesheet.models",
                 *(f"app.modules.people.application.{model}" for model in models))
    assert not _storage_imports(imports)
    assert not [name for name in imports if name.startswith(forbidden) or ".adapters." in name]
    assert any(name.startswith(f"app.modules.{module}.ports.") for name in imports)


def test_document_operations_use_ports():
    """Не возвращать БД, модели через чужие каталоги и файловые пути в сценарии заявлений."""
    imports = {name for path in _py_files(_mod_root("docs") / "application")
               for name in _import_paths(path.read_text(encoding="utf-8"), _module_of(path))}
    forbidden = ("app.core.db", "app.core.settings_store", "app.core.audit", "app.modules.docs.adapters",
                 "app.modules.people.application.Employee", "app.modules.people.models",
                 "app.modules.timesheet.models", "pathlib")
    assert not [name for name in imports if name.startswith(forbidden)]
    exchange = "app.modules.exchange.application.documents"
    allowed = {"Document", "text", "write_docx", "pdf_error", "pdf_mode", "DOCX_MEDIA_TYPE", "docx_to_pdf"}
    assert {name for name in imports if name.startswith(exchange)} <= {f"{exchange}.{item}" for item in allowed}
    assert {"app.modules.docs.ports.statements.StatementResources",
            "app.modules.docs.ports.statements.TemplateSettings"} <= imports


@pytest.mark.parametrize(("module", "scenario"), [
    ("audit", "journal"),
    ("board", "guest_screen"),
    ("board", "mine_screen"),
    ("board", "board_screen"),
    ("board", "view_screen"),
    ("board", "bookings"),
    ("board", "views"),
    ("board", "export"),
])
def test_read_scenarios_use_ports(module, scenario):
    """Включая косвенное получение моделей через публичные каталоги."""
    path = _mod_root(module) / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters." in name
                or name in {"app.core.audit.AuditLog", "app.modules.stays.application.context.load_context"}]
    assert any(name.startswith(f"app.modules.{module}.ports.") for name in imports)


def test_job_operations_use_ports():
    """Очередь, запуск, расписание и метрики не зависят от конкретной базы."""
    root = _mod_root("jobs") / "application"
    for path in _py_files(root):
        imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
        assert not _storage_imports(imports), path
        assert not [name for name in imports if name.startswith(("app.core.db", "app.modules.jobs.adapters"))], path


def test_board_exports_use_operation_port():
    """SQL, транзакции, вычисление прав из БД и запись аудита находятся за портом."""
    root = _mod_root("board") / "application"
    forbidden = ("app.core.db", "app.core.audit", "app.core.permissions",
                 "app.modules.stays.application.visibility.required_level", "app.modules.board.adapters")
    for path in _py_files(root):
        imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
        assert not _storage_imports(imports), path
        assert not [name for name in imports if name.startswith(forbidden)], path
        if path.stem in {"booking_screen", "export_screen", "chessboard_export"}:
            assert "app.modules.board.ports.export.ExportOperation" in imports, path


@pytest.mark.parametrize("module", ["tasks", "task_push"])
def test_task_operations_use_storage_ports(module):
    forbidden = ("app.core.db", "app.core.identity", "app.core.audit", "app.core.permissions.effective_permissions",
                 "app.modules.guests.models", "app.modules.stays.models",
                 "app.modules.people.application.Employee", "app.modules.people.models",
                 "app.modules.fund.application.locking", "app.modules.stays.application.mine")
    for path in _py_files(_mod_root(module) / "application"):
        imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
        assert not _storage_imports(imports), path
        assert not [name for name in imports if name.startswith(forbidden)], path
        assert not [name for name in imports if name.startswith(f"app.modules.{module}.adapters.store")], path


@pytest.mark.parametrize("scenario", ["checks", "dictionaries"])
def test_night_dictionary_operations_use_ports(scenario):
    """Справочник и сверка шаблонов не получают сессию, модели и файлы даже через каталог."""
    path = _mod_root("night") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.audit", "app.core.media", "app.core.permissions",
                 "app.modules.night.application.night")
    assert not [i for i in imports if i.startswith(forbidden) or ".catalog." in i or ".adapters." in i]
    assert any(i.startswith("app.modules.night.ports.") for i in imports)


@pytest.mark.parametrize("scenario", ["guests_list", "history", "guest_card", "guest_access", "guest_events"])
def test_guest_reads_use_ports(scenario):
    """Профили, каталог, история и календарь не получают ORM-записи или SQL-выражения."""
    path = _mod_root("stays") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters." in name
                or name in {"app.core.audit.AuditLog", "app.modules.stays.application.context.load_context"}]
    assert any(name.startswith("app.modules.stays.ports.") for name in imports)


@pytest.mark.parametrize("screen", ["fact_screen", "presence_screen", "tabel_view"])
def test_timesheet_read_operations_use_ports(screen):
    """Запросы экрана не обращаются к SQL и каталогу моделей даже через соседние модули."""
    path = _mod_root("timesheet") / "application" / f"{screen}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.permissions", "app.modules.people.application",
                 "app.modules.timesheet.models", "app.modules.timesheet.adapters",
                 "app.modules.timesheet.application.engine_common")
    assert not [name for name in imports if name.startswith(forbidden)]
    assert any(name.startswith("app.modules.timesheet.ports.") for name in imports)


@pytest.mark.parametrize("module", ["fund_drafts", "fund_draft_edit", "fund_dictionaries"])
def test_fund_writes_use_draft_store(module):
    """Правила записи не получают сессию даже через фасады фонда и ядра."""
    path = _mod_root("fund") / "application" / f"{module}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert "app.modules.fund.ports.drafts.DraftStore" in imports
    forbidden = ("app.core.db", "app.core.audit", "app.modules.fund.adapters",
                 "app.modules.fund.models", "app.modules.fund.application.locking",
                 "app.modules.fund.application.fund.draft_store")
    assert not _storage_imports(imports)
    assert not [name for name in imports if name.startswith(forbidden)]


@pytest.mark.parametrize("module", ["fund_screen", "fund_xlsx", "fund_versions"])
def test_fund_readers_use_ports(module):
    """Экран и выгрузка читают снимки без моделей."""
    path = _mod_root("fund") / "application" / f"{module}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.identity", "app.modules.fund.application.fund_drafts")
    assert not [name for name in imports if name.startswith(forbidden) or ".adapters." in name or ".catalog." in name]
    assert any(name.startswith("app.modules.fund.ports.") for name in imports)


@pytest.mark.parametrize(("module", "scenario"), [
    ("guests", "guest_fields"),
    ("guests", "vip_codes"),
    ("stays", "stays_catalog"),
    ("stays", "stays_directories"),
])
def test_guest_and_stay_dictionaries_use_ports(module, scenario):
    """Не возвращать в справочники SQL, ORM, прямое управление сессией и аудитом."""
    path = _mod_root(module) / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters." in name
                or name.startswith(("app.core.db", "app.core.audit", "app.modules.fund.application.locking"))
                or name.startswith("app.core.dictionary.")]
    assert any(name.startswith(f"app.modules.{module}.ports.") for name in imports)


@pytest.mark.parametrize("scenario", ["tabel_screen", "tabel_fill", "bulk"])
def test_tabel_writes_own_transaction_without_sql(scenario):
    path = _mod_root("timesheet") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.audit", "app.modules.people.application",
                 "app.modules.timesheet.models", "app.modules.timesheet.application.engine_common",
                 "app.modules.timesheet.adapters")
    assert not [name for name in imports if name.startswith(forbidden)]


@pytest.mark.parametrize("scenario", ["chats", "checks", "config", "recipients", "secrets", "templates"])
def test_notify_scenarios_use_store_ports(scenario):
    path = _mod_root("notify") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters.store" in name
                or name.startswith(("app.core.db", "app.core.settings_store"))]
    assert any(name.startswith("app.modules.notify.ports.store.") for name in imports)


@pytest.mark.parametrize("scenario", ["bank_entries", "engine_common", "punch_plan", "doublepay"])
def test_calculation_inputs_use_ports(scenario):
    path = _mod_root("timesheet") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    forbidden = ("app.core.db", "app.core.audit", "app.modules.people.application",
                 "app.modules.timesheet.models", "app.modules.timesheet.application.employee_card",
                 "app.modules.timesheet.adapters", "app.modules.timesheet.composition")
    assert not [name for name in imports if name.startswith(forbidden)]
    assert not _storage_imports(imports)
    assert any(name.startswith("app.modules.timesheet.ports.") for name in imports)


@pytest.mark.parametrize("scenario", [
    "reservations", "reservation_edit", "preview", "previewed", "allocation",
    "blocks", "block_edit", "ooo", "ooo_edit", "coverage", "coverage_edit", "duty",
])
def test_reservation_operations_use_ports(scenario):
    """Сессия, запросы, запись журнала и блокировка остаются в адаптерах."""
    path = _mod_root("stays") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.audit", "app.modules.fund.application.locking",
                 "app.core.external.find_external", "app.core.external.set_external",
                 "app.modules.timesheet.composition", "app.core.permissions.principal_permissions")
    assert not [i for i in imports if i.startswith(forbidden) or ".catalog." in i or ".adapters." in i]
    assert any(i.startswith("app.modules.stays.ports.") for i in imports)


@pytest.mark.parametrize(("module", "scenario", "port"), [
    ("access", "auth", "PlanReader"),
    ("timesheet", "employee_card", "ClosingReader"),
    ("timesheet", "schedule_grid", "CalendarReader"),
    ("timesheet", "punches", "PunchReaders"),
])
def test_plan_consumers_receive_ports(module, scenario, port):
    """Сценарии получают порты чтения, включая вызовы из личного кабинета."""
    path = _mod_root(module) / "application" / f"{scenario}.py"
    source = path.read_text(encoding="utf-8")
    imports = _import_paths(source, _module_of(path))
    concrete = {"SqlScreenReader", "SqlBankEntries"}
    assert not [name for name in imports if name.split(".")[-1] in concrete]
    assert not [node.attr for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Attribute) and node.attr in concrete]
    assert f"app.modules.timesheet.ports.calculations.{port}" in imports


def test_notification_dispatch_uses_outbox_port():
    """Сценарий распоряжается транзакциями через порт, запросы и модели остаются в адаптере."""
    path = _mod_root("notify") / "application" / "dispatch.py"
    source = path.read_text(encoding="utf-8")
    imports = _import_paths(source, _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".catalog." in name or ".adapters.store" in name
                or ".adapters.outbox" in name or name == "app.core.media.Photo"]
    assert any(name.startswith("app.modules.notify.ports.outbox.") for name in imports)
    assert not [node.attr for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name) and node.value.id == "db" and node.attr != "commit"]


@pytest.mark.parametrize("scenario", ["base_schedule", "schedule_edit", "schedule_helpers", "schedule_grid"])
def test_schedule_uses_storage_ports(scenario):
    path = _mod_root("timesheet") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.audit", "app.core.settings_store", "app.core.permissions",
                 "app.modules.timesheet.models", "app.modules.timesheet.adapters",
                 "app.modules.timesheet.composition", "app.modules.timesheet.bootstrap",
                 "app.modules.people.application.Employee", "app.modules.people.application.EmploymentPeriod")
    assert not [name for name in imports if name.startswith(forbidden)]
    assert any(name.startswith("app.modules.timesheet.ports.") for name in imports)


@pytest.mark.parametrize("scenario", ["night", "shift", "night_export", "night_notify"])
def test_night_reports_use_ports(scenario):
    path = _mod_root("night") / "application" / f"{scenario}.py"
    source = path.read_text(encoding="utf-8")
    imports = _import_paths(source, _module_of(path))
    assert not _storage_imports(imports)
    assert not [name for name in imports if ".adapters." in name or ".catalog." in name
                or name.startswith(("app.core.settings_store", "app.core.media.Photo", "app.core.media.photos_of"))]
    assert any(name.startswith("app.modules.night.ports.reports.") for name in imports)
    allowed = {"commit"} if scenario == "night_notify" else set()
    assert not [node.attr for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name) and node.value.id == "db" and node.attr not in allowed]


@pytest.mark.parametrize("scenario", ["shift_dictionary", "shiftrev"])
def test_shift_dictionary_uses_ports(scenario):
    path = _mod_root("timesheet") / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not _storage_imports(imports)
    forbidden = ("app.core.db", "app.core.audit", "app.modules.timesheet.composition",
                 "app.modules.timesheet.adapters", "app.modules.timesheet.models")
    assert not [name for name in imports if name.startswith(forbidden)]
    assert any(name.startswith("app.modules.timesheet.ports.") for name in imports)

@pytest.mark.parametrize(("mod", "scenario"), [
    ("night", "jobs"), ("night", "night"), ("night", "night_notify"), ("night", "shift"),
    ("notify", "jobs"), ("notify", "dispatch"), ("notify", "settings"),
])
def test_report_and_delivery_operations_do_not_depend_on_sql(mod, scenario):
    path = _mod_root(mod) / "application" / f"{scenario}.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    forbidden = ("app.core.db.", "app.core.audit.", "app.core.permissions.", "app.core.media.save_photo_ref")
    assert not _storage_imports(imports)
    assert not [name for name in imports if name.startswith(forbidden)]


def test_reset_files_use_backup_port():
    path = _mod_root("stays") / "application" / "fund_reset.py"
    imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
    assert not [name for name in imports if name.split(".")[0] in {"os", "pathlib"}
                or name == "app.core.media.BASE_DIR"]
    assert any(name.startswith("app.modules.stays.ports.backups.") for name in imports)


def test_application_dependencies() -> None:
    strict = {
        "settings.application.rules",
        "timesheet.application.punches",
        "timesheet.application.engine_settings",
        "timesheet.application.doublepay_edit",
        "timesheet.application.mgmt_screen",
        "timesheet.application.absence_statement",
        "timesheet.application.employee_card",
    }
    infrastructure = {"app.core.auth", "app.core.db", "app.core.permissions", "app.core.identity"}
    prefixes = tuple(f"{mod}." for mod in infrastructure)
    forbidden = {}
    for module in MODULES:
        for path in (*_py_files(_mod_root(module) / "application"), *_py_files(_mod_root(module) / "ports")):
            source = _module_of(path).removeprefix("app.modules.")
            imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
            violations = sorted(
                name for name in imports
                if name in infrastructure or name.startswith(prefixes)
                or "composition" in name.split(".") or (
                    source in strict and (
                        "adapters" in name.split(".")
                        or name.startswith("app.core.audit.") or name == "app.core.audit"
                    )
                )
            )
            if violations:
                forbidden[source] = violations
    assert not forbidden, forbidden


def test_operation_contracts_load_without_http_or_orm() -> None:
    # В основном процессе pytest приложение уже может быть загружено.
    result = subprocess.run(
        [sys.executable, "-c", "import sys; import app.core.operation, app.core.permission_catalog, app.core.serialization; "
         "print(','.join(sorted({'fastapi', 'sqlalchemy'} & sys.modules.keys())))"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    assert not result.stdout.strip(), result.stdout


def test_stays_routes_receive_adapters_from_bootstrap():
    offenders = []
    for path in _py_files(_mod_root("stays") / "interface"):
        for name in _import_paths(path.read_text(encoding="utf-8"), _module_of(path)):
            if name.startswith("app.modules.stays.adapters"):
                offenders.append((path.name, name))
    assert not offenders


@pytest.mark.parametrize("module", ["stays", "guests", "fund"])
def test_reservation_factories_require_typed_context(module):
    offenders = []
    for path in _py_files(_mod_root(module) / "application"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Subscript) or ast.unparse(node.value) != "Callable":
                continue
            if isinstance(node.slice, ast.Tuple) and isinstance(args := node.slice.elts[0], ast.List):
                if args.elts and ast.unparse(args.elts[0]) in {"Any", "object", "typing.Any"}:
                    offenders.append((path.name, node.lineno))
    assert not offenders


def test_fund_rules_do_not_persist_dictionary_rows():
    path = _mod_root("fund") / "application" / "fund.py"
    calls = [node.func.attr for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
    assert not {"add", "flush", "commit"}.intersection(calls)


@pytest.mark.parametrize("module", ["notify", "task_push"])
def test_delivery_operations_do_not_load_infrastructure(module):
    forbidden = ("app.core.config.", "app.core.media.", "cryptography.", "smtplib.", "pathlib.")
    for layer in ("application", "domain", "ports"):
        for path in _py_files(_mod_root(module) / layer):
            imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
            assert not [name for name in imports if "adapters" in name.split(".")
                        or (name + ".").startswith(forbidden)], path


def test_notify_package_defers_application_imports():
    import subprocess
    import sys

    subprocess.run([sys.executable, "-c", """
import sys
import app.modules.notify
assert "app.modules.notify.application" not in sys.modules
assert "app.modules.notify.adapters" not in sys.modules
"""], check=True)
    import app.modules.notify as notify

    with pytest.raises(AttributeError):
        _ = notify.missing_export


@pytest.mark.parametrize("layer", ["domain", "ports", "application"])
def test_inner_layers_import_without_infrastructure(layer: str) -> None:
    """Чистый процесс выявляет также косвенные зависимости через __init__ и ядро."""
    modules = sorted({
        _module_of(path).removesuffix(".__init__")
        for name in MODULES
        for path in _py_files(_mod_root(name) / layer)
    })
    check = """
import importlib
import sys

for name in sys.argv[1:]:
    importlib.import_module(name)
    forbidden = {"sqlalchemy", "fastapi", "app.core.db", "app.core.config", "app.core.media"} & sys.modules.keys()
    if forbidden:
        raise SystemExit(f"{name} загрузил {sorted(forbidden)}")
"""
    result = subprocess.run([sys.executable, "-c", check, *modules], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_application_uses_boundaries_for_io() -> None:
    """Зависимости внутри функций также должны проходить через порты."""
    forbidden = {"sqlalchemy", "fastapi", "httpx", "requests", "smtplib", "socket", "subprocess",
                 "cryptography", "openpyxl", "docx", "pypdf", "tempfile", "shutil"}
    for name in MODULES:
        for path in _py_files(_mod_root(name) / "application"):
            imports = _import_paths(path.read_text(encoding="utf-8"), _module_of(path))
            bad = sorted(item for item in imports if item.split(".")[0] in forbidden
                         or "adapters" in item.split(".")
                         or item.startswith(("app.core.media.", "app.core.config.", "app.core.startup_lock.")))
            assert not bad, (path, bad)


@pytest.mark.parametrize(("module", "scenario"), [("access", "auth"), ("employees", "directory")])
def test_account_scenarios_receive_password_services(module, scenario):
    path = _mod_root(module) / "application" / f"{scenario}.py"
    names = _import_paths(path.read_text(), _module_of(path))
    assert not [name for name in names if name.startswith(("app.core.security", "app.core.config", "secrets"))]


def test_bank_router_uses_composition_factory():
    path = _mod_root("timesheet") / "interface" / "bank_api.py"
    assert "SqlBankEntries" not in path.read_text()


def test_rights_store_only_provides_data_for_rank_checks():
    path = _mod_root("access") / "ports" / "rights.py"
    assert not {node.name for node in ast.walk(ast.parse(path.read_text()))
                if isinstance(node, ast.FunctionDef) and node.name.startswith("can_manage_")}
