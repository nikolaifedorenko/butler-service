"""Check CI line and branch coverage against the configured minimums."""

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict


class Counts(TypedDict):
    covered_lines: int
    num_statements: int
    covered_branches: int
    num_branches: int


TIMESHEET_DOMAIN = "app/modules/timesheet/domain/"
# Percentage points × 100. Compare counts so rounding the report cannot decide the gate.
PYTHON_MINIMUM = (10_000, 10_000)
DOMAIN_MINIMUM = (10_000, 10_000)
BROWSER_MINIMUM = (10_000, 10_000)


def percentage(hit: int, total: int) -> str:
    return f"{100 * hit / total:.2f}%" if total else "n/a"


def report(label: str, counts: Counts, minimum: tuple[int, int]) -> bool:
    lines, line_total = counts["covered_lines"], counts["num_statements"]
    branches, branch_total = counts["covered_branches"], counts["num_branches"]
    print(f"{label}: lines {lines}/{line_total} ({percentage(lines, line_total)}), "
          f"branches {branches}/{branch_total} ({percentage(branches, branch_total)})")
    passed = True
    for metric, covered, total, floor in (
        ("line", lines, line_total, minimum[0]), ("branch", branches, branch_total, minimum[1]),
    ):
        if not 0 <= covered <= total or total == 0 or 10_000 * covered < floor * total:
            print(f"{label}: {metric} coverage must be at least {floor / 100:g}%.", file=sys.stderr)
            passed = False
    return passed


def module_domain(name: str) -> bool:
    parts = name.split("/", 4)
    return len(parts) == 5 and parts[:2] == ["app", "modules"] and parts[3] == "domain"


def scope_counts(files: dict, include: Callable[[str], bool]) -> Counts:
    rows = [details["summary"] for name, details in files.items() if include(name)]
    return {
        "covered_lines": sum(row["covered_lines"] for row in rows),
        "num_statements": sum(row["num_statements"] for row in rows),
        "covered_branches": sum(row["covered_branches"] for row in rows),
        "num_branches": sum(row["num_branches"] for row in rows),
    }


def python_report(data: dict) -> int:
    if not data["meta"]["branch_coverage"]:
        print("Python coverage was collected without branch measurement.", file=sys.stderr)
        return 1
    files = data["files"]
    app_ok = report("Python application", data["totals"], PYTHON_MINIMUM)
    timesheet = scope_counts(files, lambda path: path.startswith(TIMESHEET_DOMAIN))
    timesheet_ok = report("Timesheet domain", timesheet, DOMAIN_MINIMUM)
    domains_ok = report("Python module domains", scope_counts(files, module_domain), DOMAIN_MINIMUM)
    return 0 if app_ok and timesheet_ok and domains_ok else 1


def browser_report(data: dict) -> int:
    totals = data["totals"]
    counts: Counts = {"covered_lines": totals["lines"]["covered"], "num_statements": totals["lines"]["total"],
                      "covered_branches": totals["branches"]["covered"], "num_branches": totals["branches"]["total"]}
    return 0 if report("JavaScript", counts, BROWSER_MINIMUM) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--browser", action="store_true", help="read the browser coverage report")
    args = parser.parse_args()
    data = json.loads(args.report.read_text(encoding="utf-8"))
    return browser_report(data) if args.browser else python_report(data)


if __name__ == "__main__":
    raise SystemExit(main())
