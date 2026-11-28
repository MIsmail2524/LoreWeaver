"""Regenerate every table, figure and statistic of the A3 report from stored turns.

Needs no API key and makes no model calls.
Usage: python scripts/p4_stats.py runs/a3-main/turns.jsonl results/a3
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from LoreWeaver.analysis import analyze  # noqa: E402


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns", type=Path, help="turns.jsonl of the finished run")
    parser.add_argument("output", type=Path, help="directory for tables/, figures/ and stats.json")
    parser.add_argument("--resamples", type=int, default=10_000, help="bootstrap resamples")
    arguments: argparse.Namespace = parser.parse_args()
    statistics = analyze(arguments.turns, arguments.output, arguments.resamples)
    print(f"Analyzed {statistics['turns_analyzed']} turns; wrote {arguments.output}")


if __name__ == "__main__":
    main()
