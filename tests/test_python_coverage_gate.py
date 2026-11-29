"""Keep the line gates independent of branch coverage and displayed rounding."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(("app_lines", "domain_lines", "branch_mode", "status"), [
    (9000, 9500, True, 0),
    (8999, 9500, True, 1),
    (9000, 9499, True, 1),
    (9000, 9500, False, 1),
])
def test_coverage_gate_exit_status(tmp_path, app_lines, domain_lines, branch_mode, status):
    def summary(lines):
        return {
            "covered_lines": lines, "num_statements": 10000,
            "covered_branches": 10, "num_branches": 100,
        }

    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({
        "meta": {"branch_coverage": branch_mode},
        "totals": summary(app_lines),
        "files": {"app/modules/timesheet/domain/example.py": {"summary": summary(domain_lines)}},
    }), encoding="utf-8")
    tool = Path(__file__).resolve().parents[1] / "tools" / "check_python_coverage.py"
    result = subprocess.run([sys.executable, str(tool), str(path)], capture_output=True, text=True)
    assert result.returncode == status, result.stdout + result.stderr
    if branch_mode:
        assert "branches 10/100" in result.stdout
