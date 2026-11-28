"""Group the failed turns of a run by cause, with examples and planned fixes.

Writes <out_dir>/error_analysis.md and <out_dir>/error_cases.csv. Needs no API key
and makes no model calls.
Usage: uv run python -m LoreWeaver.scripts.p4_errors runs/a3-main/turns.jsonl results/a3 [--per-category 3]
"""
import argparse
from pathlib import Path

from LoreWeaver.error_analysis import (CASES_FILE_NAME, DEFAULT_PER_CATEGORY, REPORT_FILE_NAME,
                                       write_error_analysis)
from LoreWeaver.runplan import read_rows


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns", type=Path, help="turns.jsonl of a run")
    parser.add_argument("output", type=Path, help=f"directory for {REPORT_FILE_NAME} and {CASES_FILE_NAME}")
    parser.add_argument("--per-category", type=int, default=DEFAULT_PER_CATEGORY,
                        help="example cases shown per category")
    arguments: argparse.Namespace = parser.parse_args()
    rows = read_rows(arguments.turns)
    if not rows:
        parser.error(f"no turns found in {arguments.turns}")
    summary = write_error_analysis(rows, arguments.output, str(arguments.turns), arguments.per_category)
    print(f"{summary['distinct_failure_cases']} distinct failure cases in {len(rows)} turns; "
          f"wrote {arguments.output / REPORT_FILE_NAME} and {arguments.output / CASES_FILE_NAME}")


if __name__ == "__main__":
    main()
