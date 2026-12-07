"""Ветви наблюдаемости (core/observability.py): CSRF выключен — запрос проходит,
свежая cookie без заголовка — 403 с выдачей cookie, CSP в режиме Report-Only,
HSTS по https, request_context: обработчик бросил — 500 в журнал и повторное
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


async def _next_ok(request: Request) -> Response:
    return Response("ok")


def test_csrf_disabled_passes_through(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csrf_enabled", False)
    called = {"n": 0}

    async def nxt(request):
        called["n"] += 1
        return Response("ok")

    out = asyncio.run(observability.csrf_protection(_request("POST", "/api/punches"), nxt))
    assert called["n"] == 1 and out.body == b"ok"


def test_csrf_fresh_cookie_without_header_denied(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csrf_enabled", True)
    resp = asyncio.run(observability.csrf_protection(_request("POST", "/api/punches"), _next_ok))
    assert resp.status_code == 403
    assert observability.settings.csrf_cookie_name in resp.headers.get("set-cookie", "")


def test_security_headers_report_only_and_hsts(monkeypatch):
    from app.core import observability

    monkeypatch.setattr(observability.settings, "csp_report_only", True)
    resp = asyncio.run(observability.security_headers(_request(scheme="https"), _next_ok))
    assert "content-security-policy-report-only" in resp.headers
    assert resp.headers.get("strict-transport-security")


def test_request_context_reraises_and_logs_500(monkeypatch):
    from app.core import observability

    seen: dict = {}

    def spy(request, status, started, request_id):
        seen["status"] = status

    async def boom(request):
        raise RuntimeError("обработчик упал")

    monkeypatch.setattr(observability, "_observe", spy)
    with pytest.raises(RuntimeError, match="обработчик упал"):
        asyncio.run(observability.request_context(_request(), boom))
    assert seen["status"] == 500
