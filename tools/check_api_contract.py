#!/usr/bin/env python3
"""Сверка литеральных вызовов интерфейса с OpenAPI.

Поддерживаются прямые вызовы, формы шахматки, команды фонда и карточки задач,
шаблонные строки, простые тернарные выражения, константы адресов и HTML-формы.
Для прочих литеральных путей проверяется наличие маршрута без проверки метода.

    python tools/check_api_contract.py             # ненулевой код при расхождении
    python tools/check_api_contract.py --verbose   # также маршруты без найденного вызова
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
JS_DIR = BASE / "static" / "js"
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

CALL_METHOD = {
    "api": "GET", "fetch": "GET", "multipartApi": "POST", "downloadBlob": "GET", "open": "GET",
    "fundPostFile": "POST", "staysConfirmDelete": "DELETE",
}
CUSTOM_CALLS = {"mutate", "fundWrite", "previewThenSave"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
DYNAMIC = "{}"
TEMPLATE = "`"
LEXEME = re.compile(
    r"""(?P<skip>\s+|//[^\n]*|/\*[\s\S]*?\*/)|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[\w$]+|.""",
    re.DOTALL,
)
REGEX_LITERAL = re.compile(r"/(?:\\.|(?:\[(?:\\.|[^\]\\\n])*\])|[^/\[\\\n])+/[a-z]*")
REGEX_STARTS = {"(", "[", "{", "=", ",", ":", ";", "!", "?", "return"}
OPENS = {"(": ")", "[": "]", "{": "}"}
CLOSES = set(OPENS.values())


@dataclass
class Scope:
    tokens: list[str] = field(default_factory=list)
    offsets: list[int] = field(default_factory=list)


def _scopes(source: str) -> list[Scope]:
    """Лексемы JS с отдельной областью для каждого выражения внутри шаблона."""
    scopes: list[Scope] = []

    def template(start: int) -> tuple[str, int]:
        start += 1
        parts = [TEMPLATE]
        while start < len(source):
            char = source[start]
            if char == TEMPLATE:
                return "".join([*parts, TEMPLATE]), start + 1
            if char == "\\":
                parts.append(source[start:start + 2])
                start += 2
            elif source.startswith("${", start):
                start = code(start + 2, interpolation=True)
                parts.append(DYNAMIC)
            else:
                parts.append(char)
                start += 1
        return "".join(parts), start

    def code(start: int, *, interpolation: bool = False) -> int:
        scope = Scope()
        scopes.append(scope)
        tokens = scope.tokens
        braces = 0
        while match := LEXEME.match(source, start):
            start = match.end()
            if match["skip"] is not None:
                continue
            token = match[0]
            if token == TEMPLATE:
                token, start = template(match.start())
            elif token == "/" and (not tokens or tokens[-1] in REGEX_STARTS):
                if regex := REGEX_LITERAL.match(source, match.start()):
                    start = regex.end()
                    continue
            elif token == "{":
                braces += 1
            elif token == "}":
                if interpolation and braces == 0:
                    return start
                braces -= 1
            tokens.append(token)
            scope.offsets.append(match.start())
        return start

    code(0)
    return scopes


def _split(tokens: list[str], separator: str, *, closing: str | None = None) -> Iterator[list[str]]:
    """Части аргументов, свойств объекта или тернарного выражения на текущем уровне."""
    expected: list[str] = []
    start = 0
    for index, token in enumerate(tokens):
        if not expected and token in (separator, closing):
            yield tokens[start:index]
            if token == closing:
                return
            start = index + 1
        elif token in OPENS:
            expected.append(OPENS[token])
        elif token in CLOSES:
            if not expected or token != expected.pop():
                return
    if closing is None:
        yield tokens[start:]


def _ternary(tokens: list[str]) -> tuple[list[str], list[str], list[str]] | None:
    question = list(_split(tokens, "?"))
    if len(question) != 2 or not question[0]:
        return None
    alternatives = list(_split(question[1], ":"))
    if len(alternatives) == 2:
        return question[0], alternatives[0], alternatives[1]
    return None


def _literal(tokens: list[str]) -> str | None:
    if len(tokens) == 1 and tokens[0][0] in ("'", '"', TEMPLATE):
        return tokens[0][1:-1]
    return None


def _url(tokens: list[str]) -> str | None:
    literal = _literal(tokens)
    if literal is None and len(tokens) > 2 and tokens[1] == "+":
        # Конкатенация после '?' меняет запрос, но оставляет путь известным.
        prefix = _literal(tokens[:1])
        if prefix is not None and "?" in prefix:
            literal = prefix
    return literal if literal is not None and literal.startswith("/api/") else None


def _option(opts: list[str], key: str, default: list[str]) -> list[str]:
    if len(opts) < 2 or opts[0] != "{" or opts[-1] != "}":
        return []
    result = default
    for prop in _split(opts[1:-1], ","):
        if not prop:
            continue
        if prop[0] in {".", "["}:
            # Раскрытие объекта или динамический ключ может изменить значение.
            result = []
        elif prop[0] == key or _literal(prop[:1]) == key:
            result = prop[2:] if len(prop) > 2 and prop[1] == ":" else []
    return result


@dataclass
class Request:
    choices: list[tuple[str, str]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def _request_choices(name: str, args: list[list[str]]) -> Request:
    urls = args[0]
    if name == "fundWrite":  # fundWrite(draft, method, url, body)
        if len(args) < 3:
            return Request(reasons=["не хватает аргументов команды фонда"])
        methods, urls = args[1:3]
    elif name == "previewThenSave":  # сохранение формы, предпросмотр доступен не всегда
        urls = _option(args[0], "url", [])
        methods = _option(args[0], "method", [])
    elif name == "mutate":  # mutate(path, method, body)
        methods = args[1] if len(args) > 1 else []
    else:
        methods = [repr(CALL_METHOD[name])]
        if name in {"api", "fetch"} and len(args) > 1:
            methods = _option(args[1], "method", methods)
    path_split, method_split = _ternary(urls), _ternary(methods)
    choices: Iterator[tuple[list[str], list[str]]]
    if path_split and method_split:
        if path_split[0] != method_split[0]:
            return Request(reasons=["условия выбора пути и метода различаются"])
        choices = zip(path_split[1:], method_split[1:], strict=True)
    elif path_split:
        choices = ((url, methods) for url in path_split[1:])
    elif method_split:
        choices = ((urls, method) for method in method_split[1:])
    else:
        choices = iter([(urls, methods)])
    result = Request()
    for branch, (url, method) in enumerate(choices, start=1):
        path, verb = _url(url), _literal(method)
        if path is not None and verb is not None:
            if name == "staysConfirmDelete":
                path += "/" + DYNAMIC
            verb = verb.upper()
            separator = "&" if "?" in path else "?"
            if name == "fundWrite" and verb == "DELETE":
                path += separator + "draft_id={}&rev={}"
            # В форме создания гостя нет кнопки предпросмотра.
            if name == "previewThenSave" and (verb, path.partition("?")[0]) != ("POST", "/api/stays/guests"):
                path += separator + "preview=1"
            result.choices.append((verb, path))
        else:
            missing = []
            if path is None:
                missing.append("путь API")
            if verb is None:
                missing.append("метод")
            prefix = f"ветвь {branch} — " if path_split or method_split else ""
            result.reasons.append(prefix + "не удалось определить " + " и ".join(missing))
    return result


def _literal_arguments(tokens: list[str]) -> dict[int, str]:
    """Адреса вида const name = '/api/...'; с однозначной областью видимости.

    Подставляем только целый первый аргумент запроса. Упоминание имени в любой
    другой роли (включая параметр функции) запрещает подстановку в этой области.
    """
    blocks: list[dict[str, str]] = [{}]
    seen: dict[int, tuple[str, str]] = {}
    ambiguous = set()
    declarations = set()
    for i, token in enumerate(tokens):
        if token == "{":
            blocks.append({})
        elif token == "}" and len(blocks) > 1:
            blocks.pop()
        # Только самостоятельное объявление. У const в заголовке for другая область видимости.
        elif (i >= 1 and tokens[i - 1] == "const" and i + 3 < len(tokens)
              and (i == 1 or tokens[i - 2] in {";", "{", "}", "export"})
              and tokens[i + 1] == "=" and tokens[i + 3] == ";"
              and _url([tokens[i + 2]]) is not None):
            if token in declarations:
                ambiguous.add(token)
            declarations.add(token)
            blocks[-1][token] = tokens[i + 2]
        elif re.fullmatch(r"[\w$]+", token):
            if (i >= 2 and tokens[i - 2] in CALL_METHOD and tokens[i - 1] == "("
                    and tokens[i + 1:i + 2] in ([","], [")"])
                    and (i == 2 or tokens[i - 3] != "function")):
                for block in reversed(blocks):
                    if token in block:
                        seen[i] = token, block[token]
                        break
            else:
                ambiguous.add(token)
    return {i: literal for i, (name, literal) in seen.items() if name not in ambiguous}


def _calls_in(tokens: list[str]) -> Iterator[tuple[int, Request]]:
    constants = _literal_arguments(tokens) if "const" in tokens else {}
    for index, name in enumerate(tokens[:-1]):
        if (name not in CALL_METHOD and name not in CUSTOM_CALLS) or tokens[index + 1] != "(":
            continue
        if name == "open" and tokens[max(0, index - 2):index] != ["window", "."]:
            continue
        if index and (tokens[index - 1] == "function" or (name != "open" and tokens[index - 1] == ".")):
            continue
        args = list(_split(tokens[index + 2:], ",", closing=")"))
        if args:
            if index + 2 in constants:
                args[0] = [constants[index + 2]]
            yield index, _request_choices(name, args)


@dataclass(frozen=True, order=True)
class Call:
    verb: str
    path: str
    query: tuple[str, ...]

    @classmethod
    def parse(cls, verb: str, url: str) -> Call:
        path, _, query = url.split("#", 1)[0].partition("?")
        keys = {pair.split("=", 1)[0] for pair in query.split("&")}
        return cls(verb, path.rstrip("/"), tuple(sorted(key for key in keys if re.fullmatch(r"[\w-]+", key))))


class NativeForms(HTMLParser):
    """Основное действие HTML-формы без выполнения клиентского кода."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: set[Call] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "form":
            return
        # При дублировании атрибута браузер берёт первое значение.
        fields = dict(reversed(attrs))
        action = (fields.get("action") or "").strip()
        method = (fields.get("method") or "GET").upper()
        if action.startswith("/api/") and method in {"GET", "POST"}:
            # При GET параметры action замещаются полями формы.
            url = action.partition("?")[0] if method == "GET" else action
            self.calls.add(Call.parse(method, url))


def frontend_calls() -> tuple[set[Call], set[str], list[str]]:
    forms = NativeForms()
    index_html = JS_DIR.parent / "index.html"
    if index_html.is_file():
        forms.feed(index_html.read_text(encoding="utf-8"))
        forms.close()
    calls = forms.calls
    referenced: set[str] = set()
    unresolved = []
    root = BASE if JS_DIR.is_relative_to(BASE) else JS_DIR.parent
    for js in sorted(JS_DIR.rglob("*.js")):
        source = js.read_text(encoding="utf-8")
        for scope in _scopes(source):
            referenced.update(Call.parse("", url).path for token in scope.tokens if (url := _url([token])))
            for index, request in _calls_in(scope.tokens):
                if request.reasons:
                    line = source.count("\n", 0, scope.offsets[index]) + 1
                    where = f"{js.relative_to(root)}:{line} {scope.tokens[index]}"
                    unresolved.append(f"{where} — {'; '.join(request.reasons)}")
                calls.update(Call.parse(verb, path) for verb, path in request.choices)
    return calls, referenced - {call.path for call in calls}, unresolved


def route_patterns() -> dict[str, dict[str, set[str]]]:
    """Путь → метод → имена параметров запроса."""
    # Settings требует адрес PostgreSQL при импорте. Схема читается без подключения.
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://contract:check@127.0.0.1:1/none")
    from app.main import app

    def query_keys(parameters: list[dict]) -> set[str]:
        return {param["name"] for param in parameters if param["in"] == "query"}

    return {
        path: {
            method.upper(): query_keys(operations.get("parameters", []))
            | query_keys(operation.get("parameters", []))
            for method, operation in operations.items()
            if method in HTTP_METHODS
        }
        for path, operations in app.openapi()["paths"].items()
    }


def _match_segment(call: str, route: str) -> bool:
    route = re.sub(r"\{[^}]+\}", DYNAMIC, route)
    if call == route:
        return True
    if call == DYNAMIC:
        return False  # ID не покрывается фиксированным алиасом, например 'assignees'.
    if DYNAMIC in call and DYNAMIC in route:
        return False  # Разные шаблоны с динамическими частями не доказывают совпадение.
    pattern, value = (call, route) if DYNAMIC in call else (route, call)
    # Шаблон с фиксированной частью может выбирать конкретные суффиксы export.docx и export.pdf.
    return bool(re.fullmatch(re.escape(pattern).replace(re.escape(DYNAMIC), r"[^/]+"), value))


def _candidate_paths(path: str, routes: dict[str, dict[str, set[str]]]) -> Iterator[str]:
    if path in routes:
        yield path
        return
    parts = path.split("/")
    for route in routes:
        route_parts = route.split("/")
        if len(parts) == len(route_parts) and all(map(_match_segment, parts, route_parts, strict=True)):
            yield route


def main() -> int:
    verbose = "--verbose" in sys.argv
    routes = route_patterns()
    calls, references, unresolved = frontend_calls()
    broken: list[tuple[Call, str]] = []
    used: set[tuple[str, str]] = set()
    for call in sorted(calls):
        candidates = [path for path in _candidate_paths(call.path, routes) if call.verb in routes[path]]
        if not candidates:
            broken.append((call, "маршрут или метод отсутствует"))
            continue
        for path in candidates:
            used.add((call.verb, path))
            unknown = set(call.query) - routes[path][call.verb]
            if unknown:
                broken.append((call, "неизвестные параметры: " + ", ".join(sorted(unknown))))

    for path in sorted(references):
        if not any(_candidate_paths(path, routes)):
            broken.append((Call("—", path, ()), "маршрут отсутствует, метод не определён"))

    all_routes = {(verb, path) for path, verbs in routes.items() for verb in verbs}
    print(f"Операций в OpenAPI: {len(all_routes)}\nПроверяемых вызовов: {len(calls)}\n"
          f"Путей без определённого метода: {len(references)}\n"
          f"Вызовов без определённого пути или метода: {len(unresolved)}")
    if broken:
        print("\n✗ Расхождения между интерфейсом и OpenAPI:")
        for call, reason in broken:
            print(f"   {call.verb:6} {call.path}: {reason}")
    else:
        print("✓ Проверяемые вызовы соответствуют OpenAPI")

    if verbose:
        if unresolved:
            print("\nНепроверенные вызовы и альтернативы:")
            for detail in unresolved:
                print(f"   {detail}")
        if references:
            print("\nПути, для которых проверено только наличие маршрута:")
            for path in sorted(references):
                print(f"   {path}")
        unused = sorted(all_routes - used)
        print(f"\nОперации без обнаруженного вызова с известным методом ({len(unused)}):")
        for verb, path in unused:
            print(f"   {verb:6} {path}")

    return int(bool(broken))


if __name__ == "__main__":
    raise SystemExit(main())
