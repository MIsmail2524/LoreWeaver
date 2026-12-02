"""The 30-episode set for the final evaluation (P8): the ten A3 episodes plus g01-g20.

The A3 episodes are kept as they are; they were checked to hold on the A4 world. The set is
built from the two source files, so it cannot drift from them.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

A3_EPISODES: str = "episodes/a3_episodes.yaml"
A4_EPISODES: str = "episodes/a4_episodes.yaml"
FINAL_EPISODES: str = "episodes/a4_final_episodes.yaml"
HEADER: str = ("# The 30 episodes of the final evaluation: e01-e10 (A3) then g01-g20 (A4).\n"
               "# Built by `uv run p8-build-final-set`; do not edit by hand. Run it with\n"
               "#   uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml ...\n\n")


def build_final_episodes(root: str | Path = ".") -> list[dict[str, Any]]:
    episodes: list[dict[str, Any]] = []
    for relative in (A3_EPISODES, A4_EPISODES):
        episodes += yaml.safe_load((Path(root) / relative).read_text())
    identifiers: list[str] = [episode["id"] for episode in episodes]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("an episode id appears in both files")
    return episodes


def write_final_episodes(root: str | Path = ".") -> Path:
    path: Path = Path(root) / FINAL_EPISODES
    path.write_text(HEADER + yaml.safe_dump(build_final_episodes(root), sort_keys=False, width=120, allow_unicode=True))
    return path
