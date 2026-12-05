"""Engine-only scaling benchmark at several world sizes (P7). Needs no API key.

  uv run p7-scaling-bench --sizes 4 100 500 --out results/p7
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..scaling_benchmark import DEFAULT_SIZES, benchmark_size, format_table


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=list(DEFAULT_SIZES))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--commits", type=int, default=300)
    parser.add_argument("--out", default="results/p7")
    arguments = parser.parse_args(argv)
    results = [benchmark_size(size, arguments.seed, commits=arguments.commits) for size in arguments.sizes]
    table: str = format_table(results)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    (Path(arguments.out) / "scaling_engine.json").write_text(json.dumps(results, indent=2))
    (Path(arguments.out) / "scaling_engine.md").write_text(table + "\n")
    print(table)


if __name__ == "__main__":
    main()
