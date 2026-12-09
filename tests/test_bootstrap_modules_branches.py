"""Ветви обнаружения модулей (app/bootstrap/modules.py): не-пакеты в app/modules
пропускаются."""
from __future__ import annotations

from itertools import chain


def test_discover_skips_non_package_entries(monkeypatch):
    from app.bootstrap import modules as bm

    real_iter = bm.pkgutil.iter_modules
    stray = type("Info", (), {"ispkg": False, "name": "stray_module"})()
    monkeypatch.setattr(bm.pkgutil, "iter_modules", lambda path: chain([stray], real_iter(path)))
    found = bm.discover()
    assert bm.CORE in found
