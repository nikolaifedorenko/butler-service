"""Ветви точки входа приложения (app/main.py): lifespan с migrate_on_start и без,
отчёт о расхождении схемы (нет таблиц, нет колонок, нет уникальных индексов),
раздача manifest.webmanifest и JSON-404 для неизвестных путей /api/."""
from __future__ import annotations

import asyncio

import app.main as main
from app.core.db import Base


async def _drive_lifespan() -> None:
    async with main.lifespan(main.app):
        pass


def _patch_lifespan_deps(monkeypatch) -> dict:
    called: dict = {}
    monkeypatch.setattr(main, "_check_writable_dirs", lambda: None)
    monkeypatch.setattr("app.modules.notify.application.secrets.check_key_config", lambda: None)
    monkeypatch.setattr(main, "init_db", lambda: called.setdefault("init"))
    monkeypatch.setattr(main.schema_version, "ensure_current", lambda: called.setdefault("ensure"))
    return called


def test_lifespan_migrates_on_start(monkeypatch):
    monkeypatch.setattr(main.settings, "migrate_on_start", True)
    called = _patch_lifespan_deps(monkeypatch)
    asyncio.run(_drive_lifespan())
    assert "init" in called and "ensure" not in called


def test_lifespan_ensures_schema_when_migrations_off(monkeypatch):
    monkeypatch.setattr(main.settings, "migrate_on_start", False)
    called = _patch_lifespan_deps(monkeypatch)
    asyncio.run(_drive_lifespan())
    assert "ensure" in called and "init" not in called


class _Inspector:
    def __init__(self, tables, columns, indexes):
        self._tables, self._columns, self._indexes = tables, columns, indexes

    def get_table_names(self):
        return self._tables

    def get_multi_columns(self, filter_names):
        return self._columns

    def get_multi_indexes(self, filter_names):
        return self._indexes


def test_schema_report_missing_tables(monkeypatch):
    monkeypatch.setattr(main, "inspect", lambda conn: _Inspector([], {}, {}))
    report = main.schema_report()
    assert not report["ok"] and any("таблица" in m for m in report["missing"])


def test_schema_report_missing_columns(monkeypatch):
    names = [t.name for t in Base.metadata.sorted_tables]
    monkeypatch.setattr(main, "inspect", lambda conn: _Inspector(names, {}, {}))
    report = main.schema_report()
    assert any("." in m for m in report["missing"])


def test_schema_report_missing_unique_indexes(monkeypatch):
    names = [t.name for t in Base.metadata.sorted_tables]
    columns = {(None, t.name): [{"name": c.name} for c in t.columns]
               for t in Base.metadata.sorted_tables}
    monkeypatch.setattr(main, "inspect", lambda conn: _Inspector(names, columns, {}))
    report = main.schema_report()
    assert report["missing_indexes"] > 0 and not report["ok"]


def test_manifest_served(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200
    assert "application/manifest+json" in r.headers["content-type"]


def test_api_unknown_path_returns_json_404(client):
    r = client.get("/api/definitely-not-here")
    assert r.status_code == 404 and r.json() == {"detail": "Not found"}


def test_spa_serves_existing_static_file(admin_client):
    """SPA-маршрут отдаёт существующий файл из static/ напрямую (без no-store)."""
    r = admin_client.get("/design.html")
    assert r.status_code == 200 and "no-store" not in r.headers.get("cache-control", "")
