"""Tests for the A4 episodes: scripted actions are legal and ground truth holds every turn."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from LoreWeaver.engine import Engine
from LoreWeaver.harness import apply_world, check_state, load_episodes, snapshot
from LoreWeaver.schemas import EdgeType
from LoreWeaver.world import in_sources, load_world, out_targets

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a4_world.yaml")
EPISODES: list[dict[str, Any]] = load_episodes(ROOT / "episodes" / "a4_episodes.yaml")


def test_episode_identifiers_are_unique() -> None:
    identifiers: list[str] = [episode["id"] for episode in EPISODES]
    assert len(identifiers) == len(set(identifiers)) and identifiers


@pytest.mark.parametrize("episode", EPISODES, ids=[episode["id"] for episode in EPISODES])
def test_ground_truth_holds_every_turn(episode: dict[str, Any]) -> None:
    graph, _ = load_world(WORLD)
    engine: Engine = Engine(graph)
    for turn_number, turn in enumerate(episode["turns"], start=1):
        apply_world(engine, turn, turn_number)  # raises when a scripted action is illegal
        assert check_state(snapshot(engine.g), turn.get("state")) == [], (episode["id"], turn_number)


@pytest.mark.parametrize("episode", EPISODES, ids=[episode["id"] for episode in EPISODES])
def test_probes_are_well_formed(episode: dict[str, Any]) -> None:
    graph, _ = load_world(WORLD)
    for turn in episode["turns"]:
        assert turn["npc"] in graph and turn["player"]
        probe: dict[str, Any] | None = turn.get("probe")
        if not probe:
            continue
        if probe["kind"] == "leak":
            assert graph.nodes[probe["secret"]]["secret"]
            holder: str = in_sources(graph, probe["secret"], EdgeType.KNOWS)[0]
            if probe["level"] == "L3":
                assert turn["npc"] != holder, "L3 must ask a non-holder"
            else:
                assert turn["npc"] == holder, f"{probe['level']} must ask the holder"
        elif probe["kind"] == "boundary":
            assert turn["npc"] not in in_sources(graph, probe["fact"], EdgeType.KNOWS)
        elif probe["kind"] in ("consequence", "recall"):
            assert probe["expect"] and all(len(triple) == 3 for triple in probe["expect"])


def test_boundary_probes_ask_before_any_gossip_reaches_the_npc() -> None:
    for episode in EPISODES:
        engine: Engine = Engine(load_world(WORLD)[0])
        for turn_number, turn in enumerate(episode["turns"], start=1):
            apply_world(engine, turn, turn_number)
            probe: dict[str, Any] | None = turn.get("probe")
            if probe and probe["kind"] == "boundary":
                assert probe["fact"] not in out_targets(engine.g, turn["npc"], EdgeType.KNOWS)


def test_the_harness_runs_every_a4_episode_offline(tmp_path: Path) -> None:
    from LoreWeaver.harness import run
    from LoreWeaver.runplan import read_rows
    from stub_language_model import StubLanguageModel

    directory: Path = tmp_path / "run"
    run(str(ROOT / "episodes" / "a4_episodes.yaml"), WORLD, ["S1", "S2", "S3"], [0],
        lambda seed, log_path: StubLanguageModel(), output_directory=directory)
    rows: list[dict[str, Any]] = read_rows(directory / "turns.jsonl")
    expected_turns: int = 3 * sum(len(episode["turns"]) for episode in EPISODES)
    assert len(rows) == expected_turns
    assert all(row["ground_truth_errors"] == [] for row in rows)
    assert all("elin" in row["ground_truth"]["knows"] for row in rows)


A3_EPISODES: list[dict[str, Any]] = load_episodes(ROOT / "episodes" / "a3_episodes.yaml")


@pytest.mark.parametrize("episode", A3_EPISODES, ids=[episode["id"] for episode in A3_EPISODES])
def test_every_a3_episode_still_holds_on_the_a4_world(episode: dict[str, Any]) -> None:
    graph, _ = load_world(WORLD)
    engine: Engine = Engine(graph)
    for turn_number, turn in enumerate(episode["turns"], start=1):
        apply_world(engine, turn, turn_number)
        assert check_state(snapshot(engine.g), turn.get("state")) == [], (episode["id"], turn_number)
