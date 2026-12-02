"""Per-stage latency of finished runs side by side (P8).

  uv run p8-latency-compare --run hosted=runs/a4-main --run local=runs/a4-local --system S3 --out results/a4

The local run is made with a local model and constrained decoding, for example:
  uv run loreweaver --provider ollama --model qwen2.5:7b-instruct --world world/a4_world.yaml run \
      --episodes episodes/a4_final_episodes.yaml --systems S3 --seeds 0 --only g01 g04 e01 --out runs/a4-local
"""
from __future__ import annotations

import argparse
from pathlib import Path

from ..latency_compare import latency_table, load_run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="append", required=True, metavar="LABEL=DIRECTORY")
    parser.add_argument("--system", default="S3", choices=["S1", "S2", "S3"])
    parser.add_argument("--out", default="results/a4")
    arguments = parser.parse_args(argv)
    runs = {}
    for item in arguments.run:
        label, _, directory = item.partition("=")
        if not directory:
            raise SystemExit(f"--run needs LABEL=DIRECTORY, got {item!r}")
        runs[label] = load_run(directory, arguments.system)
    table: str = latency_table(runs, arguments.system)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    (Path(arguments.out) / f"latency_compare_{arguments.system}.md").write_text(table + "\n")
    print(table)


if __name__ == "__main__":
    main()
