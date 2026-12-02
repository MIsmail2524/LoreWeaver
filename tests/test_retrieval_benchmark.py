"""Tests for the retrieval comparison and the synthetic-world command."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.memory import HashingEmbedder
from LoreWeaver.retrieval_benchmark import build_log, format_table, run_comparison
from LoreWeaver.scripts.p7_synthetic_world import main as synthetic_main


def test_every_item_in_the_log_is_unique() -> None:
    log = build_log(60)
    assert len({event.data["item"] for event, _ in log}) == 60
    with pytest.raises(ValueError, match="at most"):
        build_log(65)


def test_pinned_events_miss_old_events_and_embeddings_find_them() -> None:
    result = run_comparison(HashingEmbedder(), event_count=60, query_count=40)
    assert result["old_queries"] > 20
    assert result["recall_on_old_events"]["pinned"] == 0.0
    assert result["recall_on_old_events"]["embedding"] > 0.7
    assert result["recall"]["both"] >= max(result["recall"]["pinned"], result["recall"]["embedding"])


def test_a_log_shorter_than_the_pinned_window_needs_no_retrieval() -> None:
    result = run_comparison(HashingEmbedder(), event_count=8, query_count=8)
    assert result["old_queries"] == 0 and result["recall"]["pinned"] == 1.0
    assert result["recall_on_old_events"]["pinned"] is None


def test_the_table_names_the_embedder() -> None:
    table: str = format_table(run_comparison(HashingEmbedder(), 30, 10), "hashing")
    assert table.startswith("Embedder: hashing") and table.count("|") > 20


def test_the_command_writes_a_world_and_episodes_the_loader_accepts(tmp_path: Path) -> None:
    from LoreWeaver.harness import load_episodes
    from LoreWeaver.world import load_world

    synthetic_main(["--npcs", "30", "--out-dir", str(tmp_path), "--episodes", "2", "--turns", "3"])
    graph, _ = load_world(tmp_path / "world_30.yaml")
    episodes = load_episodes(tmp_path / "episodes_30.yaml")
    assert graph.number_of_nodes() > 100 and len(episodes) == 2 and len(episodes[0]["turns"]) == 3
