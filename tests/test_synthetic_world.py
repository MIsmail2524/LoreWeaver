"""Tests for the synthetic world generator."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.engine import Engine
from LoreWeaver.harness import apply_world, check_state, snapshot
from LoreWeaver.schemas import EdgeType
from LoreWeaver.synthetic_world import build_episodes, build_spec, holders_and_places, write_world
from LoreWeaver.world import in_sources, load_world


def load(tmp_path: Path, npc_count: int, seed: int = 0) -> nx.MultiDiGraph:
    path: Path = tmp_path / f"world{npc_count}.yaml"
    write_world(build_spec(npc_count, seed), path)
    graph, _ = load_world(path)
    return graph


@pytest.mark.parametrize("npc_count", [4, 100, 500])
def test_worlds_of_every_size_pass_the_authoring_checks(tmp_path: Path, npc_count: int) -> None:
    graph: nx.MultiDiGraph = load(tmp_path, npc_count)
    counts: dict[str, int] = holders_and_places(graph)
    assert counts["npcs"] == npc_count
    secrets: list[str] = [name for name, data in graph.nodes(data=True) if data.get("secret")]
    assert len(secrets) == max(1, npc_count // 4)
    for secret in secrets:
        assert len(in_sources(graph, secret, EdgeType.KNOWS)) == 1


def test_the_graph_grows_about_linearly(tmp_path: Path) -> None:
    small: int = holders_and_places(load(tmp_path, 100))["edges"]
    large: int = holders_and_places(load(tmp_path, 500))["edges"]
    assert 4.0 < large / small < 6.5


def test_the_same_seed_gives_the_same_world_and_another_seed_a_different_one() -> None:
    assert build_spec(30, seed=1) == build_spec(30, seed=1)
    assert build_spec(30, seed=1) != build_spec(30, seed=2)


def test_episodes_are_legal_and_probes_ask_for_facts_the_npc_knows(tmp_path: Path) -> None:
    graph: nx.MultiDiGraph = load(tmp_path, 40)
    episodes = build_episodes(graph, episode_count=3, turns_per_episode=5)
    assert len(episodes) == 3 and all(len(episode["turns"]) == 5 for episode in episodes)
    for episode in episodes:
        engine: Engine = Engine(graph.copy())
        for number, turn in enumerate(episode["turns"], start=1):
            apply_world(engine, turn, number)
            assert check_state(snapshot(engine.g), turn.get("state")) == []
            subject, relation, obj = turn["probe"]["expect"][0]
            known: list[str] = [fact for fact in engine.g.successors(turn["npc"])
                                if engine.g.nodes[fact].get("type") == "fact"]
            assert any(engine.g.nodes[fact]["subject"] == subject and engine.g.nodes[fact]["object"] == obj
                       for fact in known)
