"""Ветви сверки версии схемы (app/bootstrap/schema_version.py): конфигурация Alembic,
upgrade до head, штатная сверка на актуальной базе и отказ при отставании ревизии."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.bootstrap import schema_version


def test_config_points_at_bundled_alembic():
    cfg = schema_version.config()
    assert cfg.get_main_option("script_location") == str(
        Path(schema_version.__file__).with_name("alembic"))


def test_upgrade_runs_alembic_to_head(monkeypatch):
    seen = {}

    def fake_upgrade(cfg, revision):
        seen["revision"] = revision

    monkeypatch.setattr(schema_version.command, "upgrade", fake_upgrade)
    schema_version.upgrade()
    assert seen["revision"] == "head"


def test_ensure_current_ok_when_revision_matches_head(monkeypatch):
    import alembic.migration
    import alembic.script

    head = alembic.script.ScriptDirectory.from_config(schema_version.config()).get_current_head()
    monkeypatch.setattr(alembic.migration.MigrationContext, "configure",
                        lambda con: SimpleNamespace(get_current_revision=lambda: head))
    schema_version.ensure_current()          # ревизия совпала с head — без отказа


def test_ensure_current_rejects_stale_revision(monkeypatch):
    import alembic.script

    monkeypatch.setattr(alembic.script.ScriptDirectory, "from_config",
                        lambda cfg: SimpleNamespace(get_current_head=lambda: "9999_stale"))
    with pytest.raises(RuntimeError, match="Схема базы не обновлена"):
        schema_version.ensure_current()
