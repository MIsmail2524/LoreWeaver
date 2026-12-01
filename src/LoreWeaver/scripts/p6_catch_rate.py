"""Run the validator on a labelled proposal set and write the catch-rate table (P6)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..catch_rate import evaluate, format_table, load_labelled, summarise


def main(argv: list[str] | None = None) -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labelled_set", help="YAML file of labelled proposals")
    parser.add_argument("--world", default="world/a4_world.yaml")
    parser.add_argument("--out", default="results/p6", help="directory for the table and json")
    arguments: argparse.Namespace = parser.parse_args(argv)

    results = evaluate(arguments.world, load_labelled(arguments.labelled_set))
    summary = summarise(results)
    table: str = format_table(summary)
    name: str = Path(arguments.labelled_set).stem
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    (Path(arguments.out) / f"{name}_catch_rate.md").write_text(table + "\n")
    (Path(arguments.out) / f"{name}_catch_rate.json").write_text(json.dumps(summary, indent=2))
    print(table)


if __name__ == "__main__":
    main()
