"""Regenerate every table, figure and statistic of the A3 report from stored turns.

Also writes the cost table (t8_cost, list prices from pricing.py) and error_analysis.md.
Needs no API key and makes no model calls.
Usage: uv run p4-stats runs/a3-main/turns.jsonl results/a3 [--model openai/gpt-oss-20b]
"""
import argparse
from pathlib import Path

from LoreWeaver.analysis import analyze


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns", type=Path, help="turns.jsonl of the finished run")
    parser.add_argument("output", type=Path, help="directory for tables/, figures/ and stats.json")
    parser.add_argument("--resamples", type=int, default=10_000, help="bootstrap resamples")
    parser.add_argument("--model", default=None,
                        help="model to price the cost table with, for turns without a config.json "
                             "(default: the model in the run's config)")
    parser.add_argument("--per-category", type=int, default=3,
                        help="example cases per category in error_analysis.md")
    arguments: argparse.Namespace = parser.parse_args()
    statistics = analyze(arguments.turns, arguments.output, arguments.resamples,
                         model=arguments.model, examples_per_category=arguments.per_category)
    cost = statistics["cost"]
    priced: str = cost["unpriced"] or f"priced as {cost['model']}"
    print(f"Analyzed {statistics['turns_analyzed']} turns ({priced}); "
          f"{statistics['error_analysis']['distinct_failure_cases']} distinct failure cases; "
          f"wrote {arguments.output}")


if __name__ == "__main__":
    main()
