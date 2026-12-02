"""Tests for the engine-only scaling benchmark, on small worlds."""
from __future__ import annotations

from typing import Any

from LoreWeaver.scaling_benchmark import benchmark_size, format_table


def test_bounded_context_stays_small_while_the_whole_graph_grows() -> None:
    small: dict[str, Any] = benchmark_size(10, sample_size=5, commits=20)
    large: dict[str, Any] = benchmark_size(60, sample_size=5, commits=20)
    assert large["whole_graph"]["neighbourhood_edges_mean"] > 4 * small["whole_graph"]["neighbourhood_edges_mean"]
    assert large["bounded"]["approximate_tokens_mean"] < large["whole_graph"]["approximate_tokens_mean"]
    assert large["bounded"]["neighbourhood_edges_mean"] < 0.5 * large["whole_graph"]["neighbourhood_edges_mean"]


def test_scoping_the_entity_list_makes_the_prompt_stop_growing_with_the_world() -> None:
    small: dict[str, Any] = benchmark_size(30, sample_size=8, commits=5)
    large: dict[str, Any] = benchmark_size(240, sample_size=8, commits=5)
    assert large["bounded"]["approximate_tokens_mean"] > 3 * small["bounded"]["approximate_tokens_mean"]
    assert large["bounded_scoped"]["approximate_tokens_mean"] < 1.6 * small["bounded_scoped"]["approximate_tokens_mean"]


def test_replay_rebuilds_the_final_positions() -> None:
    result: dict[str, Any] = benchmark_size(12, sample_size=3, commits=40)
    assert result["replay_matches"] and result["replay_events"] == 40


def test_the_table_has_a_row_per_size_and_every_column() -> None:
    rows: list[dict[str, Any]] = [benchmark_size(size, sample_size=3, commits=10) for size in (6, 12)]
    lines: list[str] = format_table(rows).splitlines()
    assert len(lines) == 4 and lines[2].startswith("| 6 |") and lines[3].startswith("| 12 |")
    assert all(line.count("|") == 13 for line in lines)
