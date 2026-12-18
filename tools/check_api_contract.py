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
CUSTOM_CALLS = {"mutate", "fundWrite", "previewThenSave", "matrixModal", "col"}
FORWARDERS = {
    "api": "path", "multipartApi": "path", "downloadBlob": "path", "mutate": "path",
    "fundPostFile": "url", "fundWrite": "url", "previewThenSave": "url",
    "staysConfirmDelete": "url", "matrixModal": "url", "col": "url", "renameDictModal": "url",
}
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


class Template(str):
    """Первое выражение шаблона для адресов вида `${path}&preview=1`."""

    prefix: list[str]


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
        prefix: list[str] = []
        while start < len(source):
            char = source[start]
            if char == TEMPLATE:
                value = Template("".join([*parts, TEMPLATE]))
                value.prefix = prefix
                return value, start + 1
            if char == "\\":
                parts.append(source[start:start + 2])
                start += 2
            elif source.startswith("${", start):
                child = len(scopes)
                start = code(start + 2, interpolation=True)
                if len(parts) == 1:
                    prefix = scopes[child].tokens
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
    category: str = ""


def _request_choices(name: str, args: list[list[str]]) -> Request:
    urls = args[0]
    if name == "col":
        if len(args) < 3:
            return Request(reasons=["не указан путь справочника"])
        urls = args[2]
        methods = ["'POST'"]
    elif name == "matrixModal":
        urls = _option(args[0], "url", [])
        methods = ["'PUT'"]
    elif name == "fundWrite":  # fundWrite(draft, method, url, body)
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
            if name == "col":
                result.choices.extend((operation, path + "/" + DYNAMIC) for operation in ("PUT", "DELETE"))
        else:
            missing = []
            if path is None:
                missing.append("путь API")
            if verb is None:
                missing.append("метод")
            prefix = f"ветвь {branch} — " if path_split or method_split else ""
            result.reasons.append(prefix + "не удалось определить " + " и ".join(missing))
    return result


@dataclass
class Block:
    parent: Block | None
    bindings: dict[str, tuple[int, list[str]]] = field(default_factory=dict)
    function: str = ""
    function_scope: bool = False

    def owner(self, name: str) -> Block:
        block = self
        while name not in block.bindings and block.parent:
            block = block.parent
        return block

    def lookup(self, name: str, index: int) -> list[str]:
        start, value = self.owner(name).bindings.get(name, (index, []))
        return value if start < index else []


def _declare(block: Block, tokens: list[str], i: int) -> None:
    kind = tokens[i]
    if kind == "var":
        while block.parent and not block.function_scope:
            block = block.parent
    # Декларации в заголовке цикла и без явного завершения только затеняют имя.
    statement = next(_split(tokens[i + 1:], ";", closing="}"), [])
    end = i + 1 + len(statement)
    simple = (kind == "const" and tokens[end:end + 1] == [";"]
              and (not i or tokens[i - 1] in {";", "{", "}", "export"}))
    for declaration in _split(statement or tokens[i + 1:i + 2], ","):
        if not declaration:
            continue
        name = declaration[0]
        if name in {"[", "{"}:
            for parts in _split(declaration[1:], ",", closing=OPENS[name]):
                for part in parts:
                    block.bindings[part] = (i, [])
        else:
            value = declaration[2:] if simple and declaration[1:2] == ["="] else []
            block.bindings[name] = (i, value)


def _blocks(tokens: list[str]) -> list[Block]:
    """Сначала собираем объявления, чтобы поздний const тоже затенял внешнее имя."""
    block = Block(None)
    result = []
    opens: list[int] = []
    pairs: dict[int, int] = {}
    arrows: list[tuple[int, Block]] = []
    for i, token in enumerate(tokens):
        if token in CLOSES or token in {",", ";"}:
            while arrows and arrows[-1][0] == len(opens):
                _, block = arrows.pop()
        result.append(block)
        if token in OPENS:
            opens.append(i)
        elif token in CLOSES and opens:
            pairs[i] = opens.pop()
        if token == "{":
            block = Block(block, function=block.function)
            arrow = tokens[max(0, i - 2):i] == ["=", ">"]
            last = i - 3 if arrow else i - 1
            if last in pairs and tokens[last] == ")":
                first = pairs[last]
                if arrow and first >= 3 and tokens[first - 3:first] == ["const", "col", "="]:
                    block.function = "col"
                if first >= 2 and tokens[first - 2] == "function":
                    block.function = tokens[first - 1]
                    # Имя функционального выражения доступно в его собственном теле.
                    block.bindings[block.function] = (i, [])
                block.function_scope = arrow or (first > 0 and tokens[first - 1] not in {
                    "if", "while", "for", "switch", "with", "catch",
                })
                if block.function_scope or (first and tokens[first - 1] == "catch"):
                    for param in tokens[first + 1:last]:
                        block.bindings[param] = (i, [])
            elif arrow and last >= 0:
                block.function_scope = True
                block.bindings[tokens[last]] = (i, [])
        elif token == "}" and block.parent:
            block = block.parent
        elif token == "function" and tokens[i + 2:i + 3] == ["("]:
            # Только в однозначном контексте выражения имя остаётся внутри функции.
            # Иначе допускаем объявление после автоматической вставки точки с запятой.
            start = i - 1 if i and tokens[i - 1] == "async" else i
            if not start or tokens[start - 1] not in {"=", "(", "[", ",", "?"}:
                block.bindings[tokens[i + 1]] = (i, [])
        elif token in {"let", "const", "var"} and i + 1 < len(tokens):
            _declare(block, tokens, i)
        elif tokens[i:i + 2] == ["=", ">"] and tokens[i + 2:i + 3] != ["{"] and i:
            arrows.append((len(opens), block))
            block = Block(block, function=block.function)
            start = pairs.get(i - 1, i - 1)
            for param in tokens[start:i]:
                block.bindings[param] = (i, [])
    return result


def _append_query(value: list[str], suffix: str) -> list[str]:
    if split := _ternary(value):
        condition, left, right = split
        return condition + ["?"] + _append_query(left, suffix) + [":"] + _append_query(right, suffix)
    if url := _url(value):
        return [repr(url + suffix)]
    return value


def _resolve(expr: list[str], block: Block, index: int) -> list[str]:
    if not expr:
        return expr
    first = expr[0]
    if len(expr) == 1 and isinstance(first, Template) and first.prefix and first[3:4] in {"?", "&"}:
        return _append_query(_resolve(first.prefix, block, index), first[3:-1])
    if len(expr) > 2 and expr[1] == "+":
        prefix = _literal(expr[:1])
        if prefix and prefix.startswith("/api/") and prefix.endswith("/") and re.fullmatch(
            r"[\w$]+(?:\.[\w$]+)*", "".join(expr[2:])
        ):
            return [repr(prefix + DYNAMIC)]
        if expr[2] == "(" and expr[-1] == ")" and (split := _ternary(expr[3:-1])):
            base = block.lookup(first, index)
            suffixes = [_literal(branch) for branch in split[1:]]
            if _url(base) and all(v == "" or (v and v.startswith("?")) for v in suffixes):
                return split[0] + ["?"] + _append_query(base, suffixes[0] or "") + [":"] + _append_query(base, suffixes[1] or "")
    value = block.lookup(first, index)
    if not value:
        return expr
    if len(expr) == 1:
        if len(value) == 4 and value[1] == "(" and value[-1] == ")":
            # Привязка к объявлению строителя в месте создания константы.
            owner = block.owner(first)
            return _resolve(value, owner, owner.bindings[first][0])
        return value
    if expr[1:] == ["(", ")"] and value[:4] == ["(", ")", "=", ">"]:
        body = value[4:]
        return body[1:-1] if body[:1] == ["("] and body[-1:] == [")"] else body
    if first == "exportPath" and expr[1:2] == ["("] and expr[-1] == ")" and value.count("return") == 1:
        tail = value[value.index("return") + 1:]
        if (tail[-2:] == [";", "}"] and value[:1] == ["("] and ")" in value
                and value[value.index(")") + 1:][:2] == ["=", ">"]):
            return tail[:-2]
    if len(expr) == 4 and expr[1] == "(" and expr[3] == ")" and value[1:3] == ["=", ">"]:
        return value[3:]
    return expr


def _scoped_request(name: str, args: list[list[str]], path_scope: Block, method_scope: Block) -> Request:
    if name in {"api", "fetch"} and len(args) > 1:
        path_split = _ternary(args[0])
        method_split = _ternary(_option(args[1], "method", []))
        if path_split and method_split and path_split[0] == method_split[0]:
            if any(path_scope.owner(key) is not method_scope.owner(key) for key in path_split[0]):
                return Request(reasons=["условия выбора пути и метода используют разные переменные"])
    return _request_choices(name, args)


def _map_request(args: list[list[str]], value: list[str], path_scope: Block, method_scope: Block) -> Request:
    """Чтение из объекта с полями вида key: условие && '/api/...'."""
    result = Request()
    for number, prop in enumerate(_split(value[1:-1], ","), 1):
        if not prop:
            continue
        url = prop[2:] if prop[1:2] == [":"] else []
        if url[-3:-1] == ["&", "&"] and "?" not in url and "|" not in url:
            url = url[-1:]
        branch = _scoped_request("api", [url, *args[1:]], path_scope, method_scope)
        result.choices.extend(branch.choices)
        result.reasons.extend(f"ветвь {number} — {reason}" for reason in branch.reasons)
    return result


def _lease_import(tokens: list[str], js: Path, root: Block) -> None:
    """Единственный поддержанный импорт строителя пути, без обхода графа модулей."""
    name = "reservationEditLeasePath"
    module = js.with_name("stays_edit_lease.js")
    if name not in tokens or not module.is_file():
        return
    for index, token in enumerate(tokens):
        if token != "import" or tokens[index + 1:index + 5] != ["{", name, "}", "from"]:
            continue
        if _literal(tokens[index + 5:index + 6]) != "./stays_edit_lease.js":
            continue
        exported = _scopes(module.read_text(encoding="utf-8"))[0].tokens
        for i, part in enumerate(exported):
            if part == "export" and exported[i + 1:i + 4] == ["const", name, "="]:
                value = next(_split(exported[i + 4:], ";", closing=";"), [])
                root.bindings[name] = (index, value)
                return


def _condition_scope(expr: list[str], block: Block, index: int) -> Block:
    if _ternary(expr) or not expr:
        return block
    if isinstance(expr[0], Template) and expr[0].prefix:
        return _condition_scope(expr[0].prefix, block, index)
    if len(expr) == 1 or expr[1:2] == ["("]:
        owner = block.owner(expr[0])
        value = block.lookup(expr[0], index)
        if len(expr) == 1 and len(value) == 4 and value[1] == "(" and value[-1] == ")":
            return _condition_scope(value, owner, owner.bindings[expr[0]][0])
        if expr[1:2] == ["("] and value[1:3] == ["=", ">"]:
            # У каждого вызова стрелочной функции своя привязка параметра.
            return Block(owner, bindings={value[0]: (index, [])})
        return owner
    return block


def _calls_in(tokens: list[str], js: Path, dictionary: bool) -> Iterator[tuple[int, Request]]:
    if not any(token in CALL_METHOD or token in CUSTOM_CALLS for token in tokens):
        return
    blocks = _blocks(tokens)
    _lease_import(tokens, js, blocks[0])
    for index, name in enumerate(tokens[:-1]):
        if name == "col" and not dictionary:
            continue
        if (name not in CALL_METHOD and name not in CUSTOM_CALLS) or tokens[index + 1] != "(":
            continue
        if name == "open" and tokens[max(0, index - 2):index] != ["window", "."]:
            continue
        if index and (tokens[index - 1] == "function" or (name != "open" and tokens[index - 1] == ".")):
            continue
        args = list(_split(tokens[index + 2:], ",", closing=")"))
        if args:
            block = blocks[index]
            original = args[0]
            args[0] = _resolve(original, block, index)
            method_scope = block
            if name in {"api", "fetch"} and len(args) > 1 and args[1][:1] == ["{"]:
                method = _option(args[1], "method", [repr("GET")])
                resolved = _resolve(method, block, index)
                method_scope = _condition_scope(method, block, index)
                args[1] = ["{", "method", ":", *resolved, "}"]
            if name == "api" and len(original) == 4 and original[1] == "[" and original[3] == "]":
                mapping = block.lookup(original[0], index)
                if mapping[:1] == ["{"] and mapping[-1:] == ["}"]:
                    yield index, _map_request(args, mapping, block.owner(original[0]), method_scope)
                    continue
            request = _scoped_request(name, args, _condition_scope(original, block, index), method_scope)
            if request.reasons and not request.choices:
                if name == "open" and (_literal(args[0]) == "" or args[0][:4] == ["URL", ".", "createObjectURL", "("]):
                    request.category = "локальное окно"
                elif name == "downloadBlob" and original[1:] == [".", "backup_url"]:
                    request.category = "backup_url из ответа сервера"
                elif (block.function in FORWARDERS and len(original) == 1
                      and (original[0].prefix if isinstance(original[0], Template) else original)
                      == [FORWARDERS[block.function]]):
                    request.category = f"обёртка {block.function}"
            yield index, request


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


def _scan(classified: list[str]) -> tuple[set[Call], set[str], list[str]]:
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
        scopes = _scopes(source)
        dictionary = any(scopes[0].tokens[i:i + 6] == ["const", "col", "=", "(", "result", ","]
                         for i, token in enumerate(scopes[0].tokens) if token == "const")
        for scope in scopes:
            referenced.update(Call.parse("", url).path for token in scope.tokens if (url := _url([token])))
            for index, request in _calls_in(scope.tokens, js, dictionary):
                if request.reasons:
                    line = source.count("\n", 0, scope.offsets[index]) + 1
                    where = f"{js.relative_to(root)}:{line} {scope.tokens[index]}"
                    if request.category:
                        classified.append(f"{where} — {request.category}")
                    else:
                        unresolved.append(f"{where} — {'; '.join(request.reasons)}")
                calls.update(Call.parse(verb, path) for verb, path in request.choices)
    return calls, referenced - {call.path for call in calls}, unresolved


def frontend_calls() -> tuple[set[Call], set[str], list[str]]:
    return _scan([])


def route_patterns() -> dict[str, dict[str, set[str]]]:
    """Путь → метод → имена параметров запроса."""
    # Settings требует адрес PostgreSQL при импорте. Схема читается без подключения.
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://contract:check@127.0.0.1:1/none")
    from cryptography.fernet import Fernet
    os.environ.setdefault("FACTOR_ENCRYPTION_KEY",Fernet.generate_key().decode())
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
    classified: list[str] = []
    calls, references, unresolved = _scan(classified)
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
        if classified:
            print(f"\nОтдельно классифицированные вызовы ({len(classified)}):")
            for detail in classified:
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
