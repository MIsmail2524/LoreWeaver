"""Compare memory modes from finished runs (P8).

  uv run p8-ablation runs/a4-graph runs/a4-summary runs/a4-embedding --system S2 --out results/a4
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..ablation import compare_modes, format_report, load_mode


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directories", nargs="+", help="one finished run per memory mode, including graph")
    parser.add_argument("--system", default="S2", choices=["S2", "S3"])
    parser.add_argument("--out", default="results/a4")
    arguments = parser.parse_args(argv)
    rows_by_mode: dict = {}
    for directory in arguments.run_directories:
        mode, rows = load_mode(directory, arguments.system)
        if mode in rows_by_mode:
            raise SystemExit(f"two runs used the memory mode {mode}; give one run per mode")
        rows_by_mode[mode] = rows
    result = compare_modes(rows_by_mode)
    report: str = format_report(result, arguments.system)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    (Path(arguments.out) / "memory_ablation.md").write_text(report + "\n")
    (Path(arguments.out) / "memory_ablation.json").write_text(json.dumps(result, indent=2))
    print(report)


if __name__ == "__main__":
    main()
