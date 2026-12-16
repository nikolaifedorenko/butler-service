"""Прикладной слой обмена не импортирует инфраструктуру."""
import ast
from pathlib import Path


def test_exchange_application_imports_only_contracts_and_domain() -> None:
    root = Path(__file__).resolve().parents[2] / "app/modules/exchange/application"
    violations = []
    for source in root.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.ImportFrom):
                names = ["." * node.level + (node.module or "")]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                if name not in {"__future__", "typing", "collections.abc", "contextlib", "pathlib", "time", "..ports"} and not name.startswith("..domain."):
                    violations.append((source.name, name))
    assert violations == []


def test_importing_exchange_application_needs_no_configuration_or_formats() -> None:
    import subprocess
    import sys

    check = """
import sys
from app.modules.exchange.application import documents, tables, chessboard
for name in sys.modules:
    assert not name.startswith(('app.modules.exchange.adapters', 'app.core.config', 'app.core.media',
                                'docx', 'openpyxl', 'pypdf', 'httpx')), name
"""
    subprocess.run([sys.executable, "-c", check], check=True)


def test_registry_wires_exports_without_test_fixtures() -> None:
    import subprocess
    import sys

    check = """
from datetime import date
from app.bootstrap.registry import wire
from app.modules.exchange.application import documents, tables, chessboard
wire()
assert documents.write_docx(documents.Document([])).startswith(b'PK')
assert tables.write_xlsx([tables.Sheet("Брони")]).startswith(b'PK')
board = chessboard.Chessboard([date(2026, 1, 1)], [], {}, ["Номер"], [])
assert chessboard.write(board)[0].startswith(b'PK')
"""
    subprocess.run([sys.executable, "-c", check], check=True)
