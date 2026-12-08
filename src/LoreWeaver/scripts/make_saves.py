"""Build the demo save games (saves/*.json) from a finished run. Offline, no model calls."""
from __future__ import annotations

import argparse

from ..saves import build_all


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", default="results/a4/raw", help="folder with turns.jsonl and config.json")
    ap.add_argument("--episodes", default="episodes/a4_final_episodes.yaml")
    ap.add_argument("--world", default="world/a4_world.yaml")
    ap.add_argument("--out", default="saves")
    args = ap.parse_args(argv)
    paths = build_all(f"{args.run}/turns.jsonl", f"{args.run}/config.json", args.episodes,
                      args.world, args.out)
    for p in paths:
        print(p)


if __name__ == "__main__":
    main()
