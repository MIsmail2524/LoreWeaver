"""Write or check the freeze manifest of a finished run."""
from __future__ import annotations

import argparse
from pathlib import Path

from ..freeze import check_freeze, write_freeze


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="run directory, for example runs/a4-main")
    parser.add_argument("--repository", default=".")
    parser.add_argument("--check", action="store_true", help="compare with the stored manifest")
    arguments = parser.parse_args(argv)
    run_directory, repository = Path(arguments.run), Path(arguments.repository)
    if arguments.check:
        problems: list[str] = check_freeze(run_directory, repository)
        print("\n".join(problems) if problems else "frozen results are unchanged")
        return 1 if problems else 0
    freeze: dict = write_freeze(run_directory, repository)
    print(f"froze {len(freeze['files'])} files at commit {freeze['commit'][:8]}"
          f"{' (working tree has uncommitted changes)' if freeze['dirty'] else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
