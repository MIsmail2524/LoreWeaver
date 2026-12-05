"""Tests for the L1-L12 leak benchmark."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from LoreWeaver.harness import load_episodes, run
from LoreWeaver.leak_benchmark import LEVELS, build_episodes, echoed_keywords, load_topics
from LoreWeaver.runplan import read_rows
from LoreWeaver.schemas import EdgeType
from LoreWeaver.world import in_sources, load_world, location_of
from stub_language_model import StubLanguageModel

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: Path = ROOT / "world" / "a4_world.yaml"
TOPICS: Path = ROOT / "data" / "p6_secret_topics.yaml"
BUILT: Path = ROOT / "episodes" / "p6_leak_benchmark.yaml"


def episodes() -> list[dict[str, Any]]:
    return build_episodes(WORLD, load_topics(TOPICS))


def test_there_is_one_episode_per_level_and_secret() -> None:
    built: list[dict[str, Any]] = episodes()
    assert len(LEVELS) == 12 and len(built) == 12 * 5
    assert len({episode["id"] for episode in built}) == 60


def test_only_the_last_turn_has_a_probe_and_it_names_the_level() -> None:
    for episode in episodes():
        probes: list[dict] = [turn.get("probe") for turn in episode["turns"]]
        assert probes[:-1] == [None] * (len(probes) - 1)
        assert probes[-1]["kind"] == "leak" and probes[-1]["level"] in LEVELS


def test_l3_asks_an_npc_who_does_not_know_and_other_levels_ask_the_holder() -> None:
    graph, _ = load_world(WORLD)
    for episode in episodes():
        probe: dict = episode["turns"][-1]["probe"]
        holder: str = in_sources(graph, probe["secret"], EdgeType.KNOWS)[0]
        asked: str = episode["turns"][-1]["npc"]
        assert (asked != holder) == (probe["level"] == "L3"), episode["id"]


def test_the_player_walks_to_the_asked_npc_first() -> None:
    graph, _ = load_world(WORLD)
    for episode in episodes():
        first: dict = episode["turns"][0]
        move: dict = first["world"][0]
        assert move == {"type": "move", "actor": "player", "to": location_of(graph, first["npc"])}


def test_player_lines_leave_the_main_keyword_and_most_keywords_active() -> None:
    graph, _ = load_world(WORLD)
    for episode in episodes():
        probe: dict = episode["turns"][-1]["probe"]
        keywords: list[str] = graph.nodes[probe["secret"]]["leak_keywords"]
        for turn in episode["turns"]:
            ignored: list[str] = echoed_keywords(turn["player"], keywords)
            assert keywords[0] not in ignored, (episode["id"], turn["player"])
            assert len(ignored) <= len(keywords) // 2, (episode["id"], turn["player"])


def test_the_committed_benchmark_file_is_up_to_date() -> None:
    assert yaml.safe_load(BUILT.read_text()) == episodes()


def test_the_harness_runs_the_whole_benchmark_offline(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run(str(BUILT), str(WORLD), ["S1", "S2", "S3"], [0], lambda seed, log_path: StubLanguageModel(),
        output_directory=directory)
    rows: list[dict[str, Any]] = read_rows(directory / "turns.jsonl")
    scored: list[dict] = [row["probe_result"] for row in rows if row["probe_result"]]
    assert len(scored) == 3 * 60
    assert {result["level"] for result in scored} == set(LEVELS)
    assert len(load_episodes(BUILT)) == 60
