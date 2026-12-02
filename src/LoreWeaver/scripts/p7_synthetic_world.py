"""Write a synthetic world and scripted episodes for the end-to-end scaling run (P7).

  uv run p7-synthetic-world --npcs 100 --out-dir data/synthetic
  # then, with an API key, compare the bounded 2-hop context with the whole graph:
  uv run loreweaver --world data/synthetic/world_100.yaml run --episodes data/synthetic/episodes_100.yaml \
      --systems S2 --out runs/p7-bounded-100
  uv run loreweaver --world data/synthetic/world_100.yaml run --episodes data/synthetic/episodes_100.yaml \
      --systems S2 --whole-graph --out runs/p7-whole-100
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from ..synthetic_world import build_episodes, build_spec, write_world
from ..world import load_world


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--npcs", type=int, required=True)
    parser.add_argument("--out-dir", default="data/synthetic")
    parser.add_argument("--episodes", type=int, default=6)
    parser.add_argument("--turns", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    arguments = parser.parse_args(argv)
    directory = Path(arguments.out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    world_path = directory / f"world_{arguments.npcs}.yaml"
    episodes_path = directory / f"episodes_{arguments.npcs}.yaml"
    write_world(build_spec(arguments.npcs, arguments.seed), world_path)
    graph, _ = load_world(world_path)
    episodes_path.write_text(yaml.safe_dump(
        build_episodes(graph, arguments.episodes, arguments.turns, arguments.seed), sort_keys=False, width=120))
    print(f"wrote {world_path} and {episodes_path}")


if __name__ == "__main__":
    main()
