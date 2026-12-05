"""Cost per 1000 turns and per session from the token counts of a run."""
from __future__ import annotations

import argparse
from pathlib import Path

from ..deployment_cost import project_run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", required=True, help="turns.jsonl of a finished run")
    parser.add_argument("--out", help="write the table to this markdown file")
    arguments = parser.parse_args(argv)
    table: str = project_run(Path(arguments.turns))
    if arguments.out:
        Path(arguments.out).write_text(table)
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
