"""Контракты ядра загружаются без настроек БД и инфраструктуры."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("module", [
    "core.time", "core.external", "core.media_types",
    "modules.night.ports.reports", "modules.cars.ports.store",
    "modules.guests.ports.profiles", "modules.stays.ports.reservations",
])
def test_contract_import_is_independent_of_storage(module: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", f"import sys, app.{module}\n"
         "print(sorted({'sqlalchemy', 'fastapi', 'app.core.config', 'app.core.media'} & sys.modules.keys()))"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == "[]"


@pytest.mark.parametrize(("env", "dotenv", "expected"), [
    ({}, "", "Europe/Moscow"),
    ({}, "APP_TZ=Asia/Omsk", "Asia/Omsk"),
    ({"APP_TZ": "Europe/London"}, "APP_TZ=Asia/Omsk", "Europe/London"),
])
def test_timezone_without_database(tmp_path: Path, env: dict[str, str], dotenv: str, expected: str) -> None:
    (tmp_path / ".env").write_text(dotenv, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", "from app.core.time import TZ; print(TZ.key)"],
        cwd=tmp_path, env={"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), **env},
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected
