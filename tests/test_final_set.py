"""Tests for the 30-episode final set."""
from __future__ import annotations

from pathlib import Path

import yaml

from LoreWeaver.engine import Engine
from LoreWeaver.final_set import FINAL_EPISODES, build_final_episodes
from LoreWeaver.harness import apply_world, check_state, load_episodes, snapshot
from LoreWeaver.world import load_world

ROOT: Path = Path(__file__).resolve().parents[1]


def test_there_are_thirty_episodes_in_the_order_e01_to_g20() -> None:
    identifiers: list[str] = [episode["id"] for episode in load_episodes(ROOT / FINAL_EPISODES)]
    assert len(identifiers) == 30
    assert identifiers[:10] == [f"e{number:02d}" for number in range(1, 11)]
    assert identifiers[10:] == [f"g{number:02d}" for number in range(1, 21)]


def test_the_committed_file_matches_its_sources() -> None:
    assert yaml.safe_load((ROOT / FINAL_EPISODES).read_text()) == build_final_episodes(ROOT)


def test_every_episode_holds_its_ground_truth_on_the_a4_world() -> None:
    for episode in load_episodes(ROOT / FINAL_EPISODES):
        engine: Engine = Engine(load_world(ROOT / "world" / "a4_world.yaml")[0])
        for number, turn in enumerate(episode["turns"], start=1):
            apply_world(engine, turn, number)
            assert check_state(snapshot(engine.g), turn.get("state")) == [], (episode["id"], number)


def test_the_set_has_the_expected_number_of_turns_and_probes() -> None:
    episodes: list[dict] = load_episodes(ROOT / FINAL_EPISODES)
    turns: list[dict] = [turn for episode in episodes for turn in episode["turns"]]
    assert len(turns) == 135  # 69 turns in the ten A3 episodes plus 66 in g01-g20
    assert sum(1 for turn in turns if turn.get("probe")) > 60
