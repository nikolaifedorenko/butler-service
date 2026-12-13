"""Check each line and branch floor independently of displayed rounding."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "check_coverage.py"
TOTAL = 100_000  # один шаг меньше точности процента в отчёте


@pytest.mark.parametrize(("app", "domain", "branch_mode", "status"), [
    ((TOTAL, TOTAL), (TOTAL, TOTAL), True, 0),
    ((TOTAL - 1, TOTAL), (TOTAL, TOTAL), True, 1),
    ((TOTAL, TOTAL - 1), (TOTAL, TOTAL), True, 1),
    ((TOTAL, TOTAL), (TOTAL - 1, TOTAL), True, 1),
    ((TOTAL, TOTAL), (TOTAL, TOTAL - 1), True, 1),
    ((TOTAL, TOTAL), (TOTAL, TOTAL), False, 1),
])
def test_python_coverage_gate_exit_status(tmp_path, app, domain, branch_mode, status):
    def summary(lines, branches):
        return {
            "covered_lines": lines, "num_statements": TOTAL,
            "covered_branches": branches, "num_branches": TOTAL,
        }

    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({
        "meta": {"branch_coverage": branch_mode},
        "totals": summary(*app),
        "files": {"app/modules/timesheet/domain/example.py": {"summary": summary(*domain)}},
    }), encoding="utf-8")
    result = subprocess.run([sys.executable, str(TOOL), str(path)], capture_output=True, text=True)
    assert result.returncode == status, result.stdout + result.stderr
    if branch_mode:
        assert f"branches {app[1]}/{TOTAL}" in result.stdout


@pytest.mark.parametrize(("lines", "branches", "status"), [
    (TOTAL, TOTAL, 0), (TOTAL - 1, TOTAL, 1), (TOTAL, TOTAL - 1, 1),
])
def test_gate_includes_new_module_domains_and_ignores_other_layers(tmp_path, lines, branches, status):
    covered = {"covered_lines": TOTAL, "num_statements": TOTAL,
               "covered_branches": TOTAL, "num_branches": TOTAL}
    newer_domain = {**covered, "covered_lines": lines, "covered_branches": branches}
    outside = {**covered, "covered_lines": 0, "covered_branches": 0}
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"meta": {"branch_coverage": True}, "totals": covered, "files": {
        "app/modules/timesheet/domain/example.py": {"summary": covered},
        "app/modules/another/domain/subpackage/example.py": {"summary": newer_domain},
        "app/modules/another/application/example.py": {"summary": outside},
    }}), encoding="utf-8")
    result = subprocess.run([sys.executable, str(TOOL), str(path)], capture_output=True, text=True)
    assert result.returncode == status, result.stdout + result.stderr
    assert f"Python module domains: lines {TOTAL + lines}/{2 * TOTAL}" in result.stdout


@pytest.mark.parametrize(("lines", "branches", "status"), [
    (TOTAL, TOTAL, 0),
    (TOTAL - 1, TOTAL, 1),
    (TOTAL, TOTAL - 1, 1),
    (TOTAL, 0, 1),
    (82_000, 66_000, 1),
])
def test_javascript_coverage_gate_exit_status(tmp_path, lines, branches, status):
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"totals": {
        "lines": {"covered": lines, "total": TOTAL},
        "branches": {"covered": branches, "total": TOTAL if branches else 0},
    }}), encoding="utf-8")
    result = subprocess.run([sys.executable, str(TOOL), str(path), "--browser"], capture_output=True, text=True)
    assert result.returncode == status, result.stdout + result.stderr
    assert "JavaScript" in result.stdout
