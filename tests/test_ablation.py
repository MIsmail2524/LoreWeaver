"""Tests for the memory ablation analysis, on stub runs of one episode."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.ablation import compare_modes, format_report, load_mode, memory_activity
from LoreWeaver.harness import run
from LoreWeaver.memory import HashingEmbedder
from LoreWeaver.scripts.p8_ablation import main as ablation_main
from stub_language_model import StubLanguageModel

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a4_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a4_final_episodes.yaml")


def make_run(directory: Path, memory: str) -> Path:
    run(EPISODES, WORLD, ["S2"], [0, 1], lambda seed, log_path: StubLanguageModel(), only=["g04", "g19"],
        output_directory=directory, memory=memory, embedder=HashingEmbedder())
    return directory


def test_modes_are_read_from_the_manifests(tmp_path: Path) -> None:
    mode, rows = load_mode(make_run(tmp_path / "a", "summary"), "S2")
    assert mode == "summary" and len(rows) == 2 * (8 + 4)


def test_the_comparison_pairs_each_mode_with_the_baseline(tmp_path: Path) -> None:
    rows_by_mode: dict = {}
    for memory in ("graph", "summary", "embedding"):
        mode, rows = load_mode(make_run(tmp_path / memory, memory), "S2")
        rows_by_mode[mode] = rows
    result = compare_modes(rows_by_mode)
    assert len(result["comparisons"]) == 2 * 4 and all(0 <= item["p_value_holm"] <= 1 for item in result["comparisons"])
    assert result["tokens_per_turn"]["summary"] > result["tokens_per_turn"]["graph"]  # summaries cost tokens
    assert result["memory_activity"]["summary"]["summary_updates"] >= 1
    assert result["memory_activity"]["graph"] == {"summary_updates": 0, "drift_rejections": 0, "events_retrieved": 0}
    report: str = format_report(result, "S2")
    assert "| tokens per turn |" in report and "Holm" in report


def test_the_baseline_is_required() -> None:
    with pytest.raises(ValueError, match="baseline"):
        compare_modes({"summary": []})


def test_memory_activity_counts_each_unit_once() -> None:
    rows: list[dict] = [
        {"seed": 0, "episode": "g01", "memory": {"summary_updates": 1, "drift_rejections": 0, "retrieved": [3]}},
        {"seed": 0, "episode": "g01", "memory": {"summary_updates": 2, "drift_rejections": 1, "retrieved": []}},
    ]
    assert memory_activity(rows) == {"summary_updates": 2, "drift_rejections": 1, "events_retrieved": 1}


def test_the_command_writes_the_report(tmp_path: Path) -> None:
    runs: list[str] = [str(make_run(tmp_path / memory, memory)) for memory in ("graph", "summary")]
    ablation_main([*runs, "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "memory_ablation.md").read_text().startswith("Memory ablation on S2")
    with pytest.raises(SystemExit, match="two runs"):
        ablation_main([runs[0], runs[0], "--out", str(tmp_path / "out")])
