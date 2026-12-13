"""Стражи находок P1 внешнего ревью от 20.10.2026 — батч «фронтенд» (батч 4 плана).

Фронтенд — скрипты без сборки (ADR-0008): юнит-тестов на JS в проекте нет,
поэтому стражи здесь двух видов (прецедент — source-сканы test_critical_guards.py):

* **source-сканы** — закрепляют структуру фикса в исходниках (находка не
  вернётся молча: удаление защиты роняет тест);
* **поведенческий прогон ``httpError``** через node (чистая функция, DOM не
  нужен): 422-массив pydantic → «поле: причина», структурный 409 сохраняет
  контракт payload/status.

Находки:

* **P1-fe-1** — ``resetUserViewState`` сбрасывает ВСЁ пользовательское
  состояние: кэши справочников, сетки, фильтры, позицию UI, состояния модулей
  (carsState/nightState/settingsUI) и DOM разделов; ``searchBound`` не
  сбрасывается (стережёт одноразовую привязку document-листнера ⌘K);
* **P1-fe-2** — селектор «Значение рабочего дня» в ``rehireModal`` строится из
  ``/api/tabel-values`` (как в модалке перевода блока), а не из словаря типов
  смен (``workShifts`` давали пустые option «undefined · undefined»);
* **P1-fe-3** — ``double_title`` в title ячейки Графика экранируется (``esc``);
* **P1-fe-4** — ошибка HTTP-ответа собирается ``httpError``: 422-массив
  pydantic не попадает в тост сырым JSON;
* **P1-fe-5** — ``loadMyHistory`` обрабатывает ошибки запроса локально
  и показывает плашку в истории;
* **P1-fe-6** — ``settingsRenderScreen`` под стражей поколения рендера
  (``settingsRenderGen``) и рендерит в свежий узел (``cloneNode`` +
  ``replaceWith``): запоздалый рендер прежнего экрана не перезаписывает новый.

Поведение в сборке дополнительно стерегут смоуки (run_ui_check на трёх ролях,
сценарии settings/layers/norms/night_zones/night_cars) и ESLint no-undef.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

BASE = pathlib.Path(__file__).resolve().parent.parent
JS = BASE / "static" / "js"


def _src(rel: str) -> str:
    return (JS / rel).read_text(encoding="utf-8")


# Статические импорты проекта, включая многострочные, побочные и реэкспорт.
_STATIC_IMPORT = re.compile(
    r"""^[ \t]*(?:import|export)\s+(?:[^;'"()]*?\s+from\s+)?['"]([^'"]+)['"]""", re.MULTILINE,
)


# В import() используем литерал, чтобы проверка не пропустила обратную связь.
_DYNAMIC_CALL = re.compile(r"\bimport\s*\(")
_DYNAMIC_PATH = re.compile(r"""\s*(['"`])([^'"`]+)\1\s*\)""")


def _js_imports(source: str) -> list[str]:
    paths = _STATIC_IMPORT.findall(source)
    for call in _DYNAMIC_CALL.finditer(source):
        match = _DYNAMIC_PATH.match(source, call.end())
        if not match or "${" in match[2]:
            raise ValueError(f"Укажите буквальный путь в import(): {source[call.start():call.start() + 80]}")
        paths.append(match[2])
    return paths


def test_browser_imports_include_side_effects_and_reexports():
    source = """
import './side.js';
import {
  start, end,
} from '../../core.js';
export { screen } from './registry.js';
const load = () => import('./lazy.js');
const more = await import(
  "../extra.js"
);
"""
    assert _js_imports(source) == ["./side.js", "../../core.js", "./registry.js", "./lazy.js", "../extra.js"]


@pytest.mark.parametrize("source", ["import(path)", "import(`./${name}.js`)", "import('./' + file)"])
def test_browser_import_graph_rejects_unresolved_paths(source: str):
    with pytest.raises(ValueError, match="буквальный путь"):
        _js_imports(source)


def _js_graph() -> dict[str, set[str]]:
    graph = {}
    for path in JS.rglob("*.js"):
        deps = set()
        for specifier in _js_imports(path.read_text(encoding="utf-8")):
            target = specifier.split("?", 1)[0]
            imported = BASE / target.lstrip("/") if target.startswith("/") else path.parent / target
            resolved = imported.resolve()
            if resolved.is_relative_to(JS):
                deps.add(resolved.relative_to(JS).as_posix())
        graph[path.relative_to(JS).as_posix()] = deps
    return graph


def test_core_auth_events_do_not_introduce_import_cycles():
    """Ядро уведомляет подписчиков: ему не нужны импорты приложения или разделов."""
    imports = re.findall(r"""\bfrom\s+['"]([^'"]+)['"]""", _src("core.js"))
    assert all(path != "./app.js" and not path.startswith("./modules/") for path in imports)


def test_browser_import_cycles_do_not_spread():
    """Статические и динамические импорты вместе с реэкспортами не должны образовывать циклов."""
    graph = _js_graph()
    paths = {}
    for file, imports in graph.items():
        reached = set()
        pending = list(imports)
        while pending:
            target = pending.pop()
            if target not in reached:
                reached.add(target)
                pending.extend(graph[target])
        paths[file] = reached
    assert not _js_imports(_src("registry.js"))
    for file, imports in paths.items():
        if file == "core.js" or file.startswith("ui/"):
            assert "app.js" not in imports and not any(i.startswith("modules/") for i in imports), file
    groups = {
        frozenset(other for other in reached if file in paths[other])
        for file, reached in paths.items() if file in reached
    }
    assert not groups, groups


def test_absence_binds_context_before_fetching_employee_data():
    body = _body(_src("modules/docs.js"), "async function printAbsenceRequest(")
    assert "authContextSnapshot()" in body.partition("await absencePeriodInfo")[0]
    assert "started" in body.partition("printWindow(")[2]


def test_print_mount_has_synchronous_cookie_guard():
    core = _src("core.js")
    assert "getCookie('tt_auth_context')" in core
    body = _body(_src("modules/docs.js"), "async function printWindow(")
    assert "authContextIsCurrent(started)" in body
    assert "current()" in body.partition("await r.text()")[2].partition("document.createElement('iframe')")[0]
    assert "current()" in body.partition("interval = setInterval")[2].partition("document.body.appendChild")[0]


def test_expiry_requires_live_session_verdict():
    body = _body(_src("core.js"), "function expireAuthContext(")
    assert "fetch('/api/auth/context'" in body.partition("publishAuthContext(null)")[0]
    assert "status === 401" in body.partition("publishAuthContext(null)")[0]


def test_privileged_shell_releases_state_and_guards_employee_history():
    app = _src("app.js")
    assert "deactivateShell()" in _body(app, "function showLogin(")
    assert "resetUserViewState()" in _body(app, "function deactivateShell(")
    history = _body(_src("modules/employees.js"), "function employeeCard(")
    assert "authContextIsCurrent(started)" in history.partition("/history")[2].partition("openModal(")[0]
    assert "state.user" in _body(_src("ui/palette.js"), "function show(").partition("open = true")[0]


def test_authenticated_data_is_checked_before_delivery_to_views():
    body = _body(_src("core.js"), "async function api(")
    assert "authContextIsCurrent(started)" in body.partition("const data = parseBody")[2].partition("return data")[0]


@pytest.mark.skipif(shutil.which("node") is None, reason="node недоступен")
def test_boot_reconciles_a_rejected_identity_before_activating_the_shell():
    """Exercise the boot decision in isolation, with a rejected final identity verdict."""
    boot = _body(_src("app.js"), "async function bootApp()")
    script = """
const calls = [];
const state = { user: null };
const identity = { context: 'fixture', eventId: 'initial' };
const capturedBeforePreparation = new WeakSet();
const authContextSnapshot = () => {
  const snapshot = { ...identity };
  if (!calls.includes('prepare')) capturedBeforePreparation.add(snapshot);
  return snapshot;
};
const authContextIsCurrent = snapshot => {
  if (!capturedBeforePreparation.has(snapshot)) throw Error('missing initiating snapshot');
  return false;
};
const loginSubmitted = 'login';
const sessionStorage = { getItem: () => null, removeItem() {} };
const location = { search: '', reload: () => calls.push('reload') };
const api = async path => path === '/api/auth/me' ? { auth_context: 'fixture', user: {} } : {};
const getCookie = () => 'fixture';
const adoptAuthContext = () => {};
const syncServerClock = () => {};
const loadMediaLimits = async () => { calls.push('prepare'); };
const enterApp = async () => { calls.push('enter'); };
const expireAuthContext = snapshot => {
  if (!capturedBeforePreparation.has(snapshot)) throw Error('reconciling wrong snapshot');
  calls.push('reconcile');
};
const showLogin = () => { calls.push('login'); };
"""
    proc = subprocess.run(["node", "-e", script + boot + """
bootApp().then(() => console.log(JSON.stringify({ calls, user: state.user })));
"""], capture_output=True, text=True, check=True, timeout=10)
    assert json.loads(proc.stdout) == {"calls": ["prepare", "reconcile"], "user": None}


def _body(src: str, fn_name: str) -> str:
    """Тело функции/блока от `fn_name` до первой закрывающей `}` в колонке 0."""
    start = src.index(fn_name)
    end = re.search(r"^}", src[start:], re.M)
    return src[start:start + end.end()] if end else src[start:]


# ── P1-fe-1: resetUserViewState — полный сброс ────────────────────────────────

def test_fe1_reset_clears_caches_modules_and_dom():
    app = _src("app.js")
    body = _body(app, "function resetUserViewState(")
    # кэши справочников и данных
    for needle in ("state.employees = []", "state.shiftTypes = []",
                   "state.departments = []", "state.subdivisions = []",
                   "state.docKinds = []", "state.docPlaceholders = {}",
                   "state.tabelCodes = []", "state.grid = null",
                   "state.timesheet = null", "state.status = null"):
        assert needle in body, f"resetUserViewState не сбрасывает {needle!r}"
    # фильтры и позиция UI — на «сегодня» по часам объекта
    for needle in ("state.filterDept = 'all'", "state.filterText = ''",
                   "state.expanded = new Set()", "resetUserCalendar(localTime)"):
        assert needle in body, f"resetUserViewState не сбрасывает {needle!r}"
    calendar = _body(app, "function resetUserCalendar(")
    for needle in ("syncServerClock(localTime)", "const today = todayISO()",
                   "state.year = year", "state.month = month", "state.attDate = today", "state.dpYear = year"):
        assert needle in calendar, f"resetUserCalendar не выставляет {needle!r}"
    assert "resetScreens()" in body
    assert "resetScreens = reset" in _body(app, "function startApp(")
    bootstrap = _src("bootstrap.js")
    assert bootstrap.count("startApp(") == 1
    for reset in ("staysResetUserState", "staysGuestsResetUserState", "resetCars", "resetNight", "resetSettings"):
        assert bootstrap.count(f"{reset}()") == 1
    for name, state in (("cars", "carsState"), ("night", "nightState"), ("settings", "settingsUI")):
        reset = _body(_src(f"modules/{name}.js"), f"function reset{name.title()}(")
        assert state in reset
    # DOM разделов — в начальное пустое состояние
    assert "$$('.view')" in body


def test_fe1_reset_keeps_search_bound_flag():
    """searchBound — флаг ОДНОРАЗОВОЙ привязки document-листнера ⌘K (не снимается):
    сброс флага удвоил бы обработчик при следующем входе в настройки."""
    body = _body(_src("app.js"), "function resetUserViewState(")
    settings = _src("modules/settings.js")
    body += _body(settings, "function resetSettings(")
    body += settings.split("const emptySettings =", 1)[1].split("export const settingsUI", 1)[0]
    assert not re.search(r"searchBound\s*[:=]", body)


# ── P1-fe-2: rehireModal — значение рабочего дня из /api/tabel-values ─────────

def test_fe2_rehire_pattern_uses_tabel_values():
    src = _src("modules/employees.js")
    body = _body(src, "async function rehireModal(")
    assert "/api/tabel-values" in body, "rehireModal не грузит значения Табеля"
    assert "patternFields('rh', selectedKind(), values, today)" in body
    assert "collectPatternFields(m, 'rh', selectedKind(), date)" in body
    # словарь типов смен больше не подменяет значения Табеля (упоминание в
    # комментарии допустимо — проверяем отсутствие объявления и обращения)
    assert "state.shiftTypes" not in body
    assert not re.search(r"^\s*(?:const|let|var)\s+workShifts\b", body, re.M)


# ── P1-fe-3: double_title экранирован ─────────────────────────────────────────

def test_fe3_double_title_escaped():
    offenders = []
    for path in sorted(JS.rglob("*.js")):
        text = path.read_text(encoding="utf-8")
        if "from '../ui/html.js'" in text:
            continue            # шаблоны lit-html экранируют каждую вставку сами (ADR-0013, раздел 7)
        for m in re.finditer(r"double_title", text):
            line = text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.end())]
            if "esc(" not in line:
                offenders.append(f"{path.name}: {line.strip()[:100]}")
    assert offenders == []


# ── P1-fe-4: httpError — 422 не сырым JSON ────────────────────────────────────

def test_fe4_api_uses_http_error():
    core = _src("core.js")
    assert "function httpError(msg, status)" in core
    assert "Array.isArray(msg)" in _body(core, "function httpError(")
    # оба транспорта бросают через общий разбор
    assert core.count("throw httpError(msg, res.status)") == 2, \
        "api() и multipartApi() обязаны использовать httpError"


@pytest.mark.skipif(shutil.which("node") is None, reason="node недоступен")
def test_fe4_http_error_behaviour():
    """Прогон чистой функции в node: 422-массив → «поле: причина»; структурный
    409 сохраняет контракт (message/payload/status); строковый detail — как был."""
    core = _src("core.js")
    fn = re.search(r"function httpError\(msg, status\) \{[\s\S]*?\n\}", core).group(0)
    script = fn + """
const e1 = httpError([{ loc: ['body', 'year'], msg: 'Input should be a valid integer',
                        type: 'int_parsing' }], 422);
if (e1.message !== 'year: Input should be a valid integer') { console.error('422:', e1.message); process.exit(1); }
if (e1.status !== 422 || !Array.isArray(e1.payload)) process.exit(2);
const e2 = httpError({ message: 'Перехват области', area: 7 }, 409);
if (e2.message !== 'Перехват области' || e2.payload.area !== 7 || e2.status !== 409) process.exit(3);
const e3 = httpError('Период закрыт', 409);
if (e3.message !== 'Период закрыт' || e3.status !== undefined || e3.statusCode !== 409) process.exit(4);
const e4 = httpError([], 422);
if (e4.message !== 'Ошибка 422') process.exit(5);
process.exit(0);
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr or proc.stdout


# ── P1-fe-5: loadMyHistory — вызов с catch ────────────────────────────────────

def test_fe5_load_my_history_has_catch():
    src = _src("modules/me.js")
    assert "loadMyHistory(s.today)" in _body(src, "function renderMe(")
    body = _body(src, "async function loadMyHistory(")
    attempt, error, recovery = body.partition("catch (e)")
    assert error and "try {" in attempt and "await api(" in attempt
    assert "if (current()) render" in recovery and "Историю отметок не загрузить" in recovery


# ── P1-fe-6: гонка settingsRenderScreen ───────────────────────────────────────

def test_fe6_settings_render_guarded_by_generation():
    src = _src("modules/settings.js")
    assert re.search(r"^let settingsRenderGen = 0;", src, re.M), \
        "нет счётчика поколений рендера"
    body = _body(src, "async function settingsRenderScreen(")
    # свежий узел: запоздалый рендер пишет в отсоединённый старый узел
    assert "old.cloneNode(false)" in body and "old.replaceWith(body)" in body
    # поколение: инкремент на входе, страж в обработке сбоя и страж перед
    # обновлением черновых панелей
    assert "++settingsRenderGen" in body
    assert "gen === settingsRenderGen" in body
    assert "gen !== settingsRenderGen" in body
