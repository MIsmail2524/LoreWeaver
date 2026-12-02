"""Tests for running episodes with the memory modes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from LoreWeaver.harness import run
from LoreWeaver.memory import HashingEmbedder
from LoreWeaver.runplan import read_rows
from stub_language_model import StubLanguageModel

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a4_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a4_episodes.yaml")


def run_g04(directory: Path, memory: str, systems: list[str] | None = None, **options: Any) -> Path:
    return run(EPISODES, WORLD, systems or ["S2"], [0], lambda seed, log_path: StubLanguageModel(),
               only=["g04"], output_directory=directory, memory=memory, embedder=HashingEmbedder(), **options)


def test_graph_mode_rows_carry_no_memory_info(tmp_path: Path) -> None:
    run_g04(tmp_path / "run", "graph")
    rows: list[dict] = read_rows(tmp_path / "run" / "turns.jsonl")
    assert {row["memory"] for row in rows} == {None} and {row["memory_tokens"] for row in rows} == {0}


def test_summary_memory_updates_every_sixth_turn_and_counts_its_tokens(tmp_path: Path) -> None:
    run_g04(tmp_path / "run", "summary")
    rows: list[dict] = read_rows(tmp_path / "run" / "turns.jsonl")
    assert len(rows) == 8
    assert [row["memory_tokens"] > 0 for row in rows] == [False] * 5 + [True] + [False] * 2
    assert rows[-1]["memory"]["summary_updates"] >= 1
    stub_call_tokens: int = 20
    assert sum(row["tokens"][0] + row["tokens"][1] for row in rows) > 8 * stub_call_tokens


def test_embedding_memory_records_what_it_retrieved(tmp_path: Path) -> None:
    run_g04(tmp_path / "run", "embedding")
    rows: list[dict] = read_rows(tmp_path / "run" / "turns.jsonl")
    assert all(row["memory"]["mode"] == "embedding" for row in rows)
    assert all(isinstance(row["memory"]["retrieved"], list) for row in rows)


def test_s1_ignores_memory(tmp_path: Path) -> None:
    run_g04(tmp_path / "run", "summary+embedding", systems=["S1"])
    rows: list[dict] = read_rows(tmp_path / "run" / "turns.jsonl")
    assert {row["memory"] for row in rows} == {None}


def test_the_manifest_names_the_memory_mode_and_resume_refuses_a_change(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_g04(directory, "summary")
    assert json.loads((directory / "config.json").read_text())["memory"] == "summary"
    with pytest.raises(ValueError, match="memory"):
        run_g04(directory, "graph", resume=True)


def test_the_default_mode_matches_runs_written_before_memory_existed(tmp_path: Path) -> None:
    from LoreWeaver.manifest import incompatibilities

    assert [problem for problem in incompatibilities({}, {"memory": "graph"}) if problem.startswith("memory")] == []
    assert incompatibilities({}, {"memory": "summary"})[-1].startswith("memory")


def test_whole_graph_mode_puts_every_edge_in_the_prompt_and_is_recorded(tmp_path: Path) -> None:
    from LoreWeaver.context import build_context, neighbourhood
    from LoreWeaver.world import load_world

    graph, _ = load_world(WORLD)
    bounded: int = len(neighbourhood(graph, "elin", 1))
    whole: int = len(build_context(graph, "elin", [], radius=None)["neighbourhood"])
    assert whole > bounded and whole == len(neighbourhood(graph, "elin", 20))
    directory: Path = tmp_path / "run"
    run(EPISODES, WORLD, ["S2"], [0], lambda seed, log_path: StubLanguageModel(), only=["g01"],
        output_directory=directory, context_radius=None)
    assert json.loads((directory / "config.json").read_text())["context_radius"] is None
    with pytest.raises(ValueError, match="context_radius"):
        run(EPISODES, WORLD, ["S2"], [0], lambda seed, log_path: StubLanguageModel(), only=["g01"],
            output_directory=directory, resume=True, context_radius=2)


def test_scoped_entities_shrink_the_prompt_and_leave_the_default_alone(tmp_path: Path) -> None:
    from LoreWeaver.context import build_context
    from LoreWeaver.prompts import s2_system
    from LoreWeaver.world import load_world

    graph, _ = load_world(WORLD)
    plain: str = s2_system(graph, build_context(graph, "elin", []))
    scoped: str = s2_system(graph, build_context(graph, "elin", [], scope_entities=True))
    assert "Entity ids: " in plain and len(scoped) < len(plain)
    for needed in ("elin", "boathouse", "player", "boat_oar", "signal_flag", "lighthouse"):
        assert needed in scoped.split("Entity ids: ")[1]
    directory: Path = tmp_path / "run"
    run(EPISODES, WORLD, ["S2"], [0], lambda seed, log_path: StubLanguageModel(), only=["g01"],
        output_directory=directory, scope_entities=True)
    assert json.loads((directory / "config.json").read_text())["scope_entities"] is True
