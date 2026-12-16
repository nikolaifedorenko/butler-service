"""Ветви наблюдаемости (core/observability.py): CSRF выключен — запрос проходит,
свежая cookie без заголовка — 403 с выдачей cookie, CSP в режиме Report-Only,
HSTS по https, ASGI: обработчик бросил — 500 в журнал и повторное
возбуждение."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import Request
from fastapi.responses import Response


def _request(method: str = "GET", path: str = "/api/x", scheme: str = "http",
             headers: dict[str, str] | None = None) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": method, "path": path,
                    "raw_path": path.encode(), "query_string": b"",
                    "headers": raw, "scheme": scheme, "server": ("test", 80),
                    "client": ("127.0.0.1", 1234)})


def _run(request, app):
    from app.core import observability

    messages = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        messages.append(message)

    asyncio.run(observability.TransportMiddleware(app)(request.scope, receive, send))
    return messages


async def _next_ok(scope, receive, send):
    await receive()
    await Response("ok")(scope, receive, send)


def test_csrf_disabled_passes_through(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csrf_enabled", False)
    messages = _run(_request("POST", "/api/punches"), _next_ok)
    assert messages[0]["status"] == 200 and messages[1]["body"] == b"ok"


def test_csrf_fresh_cookie_without_header_denied(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csrf_enabled", True)
    async def forbidden(*args):
        pytest.fail("Отклонённый запрос дошёл до обработчика")

    start, _ = _run(_request("POST", "/api/punches"), forbidden)
    assert start["status"] == 403
    headers = dict(start["headers"])
    assert observability.settings.csrf_cookie_name.encode() in headers[b"set-cookie"]
    assert headers[b"x-request-id"] and headers[b"x-frame-options"] == b"DENY"


def test_security_headers_report_only_and_hsts(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csp_report_only", True)
    start, _ = _run(_request(scheme="https"), _next_ok)
    headers = dict(start["headers"])
    assert b"content-security-policy-report-only" in headers
    assert headers[b"strict-transport-security"]


def test_request_context_reraises_and_logs_500(monkeypatch):
    from app.core import observability

    seen: dict = {}

    def spy(request, status, started, request_id):
        seen["status"] = status

    async def boom(*args):
        raise RuntimeError("обработчик упал")

    monkeypatch.setattr(observability, "_observe", spy)
    with pytest.raises(RuntimeError, match="обработчик упал"):
        _run(_request(), boom)
    assert seen["status"] == 500


# ── JSON-лог доступа, метрики, сборщики ───────────────────────────────────────

def test_access_log_handler_attached_when_json_logging(monkeypatch):
    """При LOG_JSON=1 логер butler.access получает handler ещё при импорте модуля.
    Модуль перезагружаем в том же процессе: счётчики prometheus подменены заглушками,
    иначе повторная регистрация упадёт (дубликат имён в реестре)."""
    import importlib
    import logging

    from app.core import observability

    class _Stub:
        def __init__(self, *args, **kwargs):
            pass

        def labels(self, *args):
            return self

        def inc(self):
            pass

        def observe(self, _value):
            pass

    monkeypatch.setattr(observability.settings, "log_json", True)
    monkeypatch.setattr("prometheus_client.Counter", _Stub)
    monkeypatch.setattr("prometheus_client.Histogram", _Stub)
    observability._access_log.handlers.clear()
    importlib.reload(observability)
    assert observability._access_log.handlers
    assert observability._access_log.level == logging.INFO
    assert observability._access_log.propagate is False


def test_observe_never_fails_on_metrics(monkeypatch):
    """Сбой метрик (prometheus) не роняет запрос: исключение глотается."""
    import time
    from types import SimpleNamespace

    from app.core import observability

    class _Boom:
        def labels(self, *args):
            raise RuntimeError("prometheus упал")

    monkeypatch.setattr(observability.settings, "metrics_enabled", True)
    monkeypatch.setattr(observability, "_PROM_OK", True)
    monkeypatch.setattr(observability, "_HTTP_COUNT", _Boom())
    monkeypatch.setattr(observability.settings, "log_json", False)
    request = SimpleNamespace(method="GET", scope={}, url=SimpleNamespace(path="/api/x"), client=None)
    assert observability._observe(request, 200, time.perf_counter(), "rid") is None


def test_observe_writes_json_access_log(monkeypatch, caplog):
    """LOG_JSON: запрос (кроме /api/health и /metrics) — JSON-строкой в butler.access."""
    import json as jsonlib
    import logging
    import time
    from types import SimpleNamespace

    from app.core import observability

    monkeypatch.setattr(observability.settings, "metrics_enabled", False)
    monkeypatch.setattr(observability.settings, "log_json", True)
    request = SimpleNamespace(method="POST", scope={}, url=SimpleNamespace(path="/api/punches"),
                             client=SimpleNamespace(host="10.0.0.7"))
    with caplog.at_level(logging.INFO, logger="butler.access"):
        observability._observe(request, 201, time.perf_counter(), "rid-1")
    record = next(r for r in caplog.records if r.name == "butler.access")
    entry = jsonlib.loads(record.getMessage())
    assert (entry["method"], entry["path"], entry["status"], entry["request_id"]) == \
           ("POST", "/api/punches", 201, "rid-1")


def test_register_collector_with_metrics_enabled(monkeypatch):
    """METRICS_ENABLED: сборщик регистрируется в реестре prometheus."""
    from types import SimpleNamespace

    from app.core import observability

    monkeypatch.setattr(observability.settings, "metrics_enabled", True)
    registered: list = []
    monkeypatch.setattr("prometheus_client.REGISTRY", SimpleNamespace(register=registered.append))
    observability.register_collector("collector")
    assert registered == ["collector"]


def test_client_ip_ignores_invalid_forwarded_address(monkeypatch):
    """X-Forwarded-For с битым адресом не подменяет peer."""
    from app.core import net

    monkeypatch.setattr(net.settings, "trust_proxy_headers", True)
    request = _request(headers={"X-Forwarded-For": "не-ip"})
    assert net.client_ip(request) == "127.0.0.1"
    assert net.client_ip(_request()) == "127.0.0.1"      # заголовка нет — тоже peer


def test_static_disconnect_before_headers(monkeypatch, tmp_path):
    """FileResponse может закончить работу до заголовков при уходе клиента."""
    from fastapi import FastAPI
    from starlette.middleware.gzip import GZipMiddleware
    from starlette.responses import FileResponse

    from app.core import observability

    statuses = []
    monkeypatch.setattr(observability, "_observe", lambda req, status, *_: statuses.append(status))
    app = FastAPI()
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    observability.register(app)
    # Как при отдаче статики, метаданные уже известны. GZip ждёт тело,
    # а отключение приходит до первого чтения с диска.
    asset = tmp_path / "app.js"
    asset.write_bytes(b" " * 2048)
    app.mount("/static", FileResponse(asset, stat_result=asset.stat()))

    async def receive():
        return {"type": "http.disconnect"}

    messages = []

    async def send(message):
        messages.append(message)

    scope = _request(path="/static/js/app.js", headers={"Accept-Encoding": "gzip"}).scope
    scope["asgi"] = {"version": "3.0", "spec_version": "2.3"}
    asyncio.run(app(scope, receive, send))
    assert statuses == [499]
    assert messages == []


def test_missing_response_on_live_connection_is_an_error():
    async def empty(scope, receive, send):
        await receive()

    with pytest.raises(RuntimeError, match="No response returned"):
        _run(_request(), empty)


def test_stream_error_after_headers_propagates_once(monkeypatch):
    from app.core import observability

    statuses = []
    monkeypatch.setattr(observability, "_observe", lambda req, status, *_: statuses.append(status))

    async def broken(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("сбой потока")

    with pytest.raises(RuntimeError, match="сбой потока"):
        _run(_request(), broken)
    assert statuses == [200]


def test_disconnect_does_not_hide_handler_failure(monkeypatch):
    from app.core import observability

    statuses = []
    monkeypatch.setattr(observability, "_observe", lambda req, status, *_: statuses.append(status))

    async def closed():
        return {"type": "http.disconnect"}

    async def broken(scope, receive, send):
        await receive()
        raise RuntimeError("сбой после отключения")

    async def unexpected(message):
        pytest.fail("Ответ отключившемуся клиенту")

    with pytest.raises(RuntimeError, match="сбой после отключения"):
        asyncio.run(observability.TransportMiddleware(broken)(_request().scope, closed, unexpected))
    assert statuses == [500]


def test_lifespan_passes_through():
    request = _request()
    request.scope["type"] = "lifespan"

    async def startup(scope, receive, send):
        await send({"type": "lifespan.startup.complete"})

    assert _run(request, startup) == [{"type": "lifespan.startup.complete"}]


def test_static_response_preserves_cache_and_existing_cookie(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csrf_enabled", True)
    response = Response("file", headers={"cache-control": "no-cache"})
    response.set_cookie("existing", "1")
    start, _ = _run(_request(path="/static/js/app.js"), response)
    assert dict(start["headers"])[b"cache-control"] == b"no-cache"
    cookies = [v for k, v in start["headers"] if k == b"set-cookie"]
    assert len(cookies) == 2 and cookies[0].startswith(b"existing=")
    assert cookies[1].startswith(observability.settings.csrf_cookie_name.encode() + b"=")
