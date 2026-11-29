"""Report Python line and branch coverage and enforce the existing line thresholds."""

import json
import sys
from pathlib import Path
from typing import TypedDict


class Counts(TypedDict):
    covered_lines: int
    num_statements: int
    covered_branches: int
    num_branches: int


DOMAIN = "app/modules/timesheet/domain/"


def percentage(hit: int, total: int) -> str:
    return f"{100 * hit / total:.2f}%" if total else "n/a"


def report(label: str, counts: Counts, line_min: int) -> bool:
    lines, total = counts["covered_lines"], counts["num_statements"]
    branches, branch_total = counts["covered_branches"], counts["num_branches"]
    print(f"{label}: lines {lines}/{total} ({percentage(lines, total)}), "
          f"branches {branches}/{branch_total} ({percentage(branches, branch_total)})")
    if total == 0 or 100 * lines < line_min * total:
        print(f"{label}: line coverage must be at least {line_min}%.", file=sys.stderr)
        return False
    return True


def main(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data["meta"]["branch_coverage"]:
        print("Python coverage was collected without branch measurement.", file=sys.stderr)
        return 1
    domain = [details["summary"] for name, details in data["files"].items()
              if name.startswith(DOMAIN)]
    domain_counts: Counts = {  # keys are identical to a coverage.py file summary
        "covered_lines": sum(row["covered_lines"] for row in domain),
        "num_statements": sum(row["num_statements"] for row in domain),
        "covered_branches": sum(row["covered_branches"] for row in domain),
        "num_branches": sum(row["num_branches"] for row in domain),
    }
    app_ok = report("Python application", data["totals"], line_min=90)
    domain_ok = report("Timesheet domain", domain_counts, line_min=95)
    return 0 if app_ok and domain_ok else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
