"""Tests for the analysis: a full stub run goes in, tables, figures and statistics come out."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from stub_language_model import StubLanguageModel

from LoreWeaver.analysis import analyze, format_milliseconds, format_rate, turn_stage_seconds
from LoreWeaver.harness import run

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a3_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a3_episodes.yaml")


@pytest.fixture(scope="module")
def stub_run_directory(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """All three systems, two seeds and every episode, with the harmless stub model."""
    directory: Path = tmp_path_factory.mktemp("stub_run") / "run"
    stub: StubLanguageModel = StubLanguageModel()
    run(EPISODES, WORLD, ["S1", "S2", "S3"], [0, 1], lambda seed, log_path: stub,
        output_directory=directory)
    return directory


@pytest.fixture(scope="module")
def analysis_directory(stub_run_directory: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory: Path = tmp_path_factory.mktemp("analysis")
    analyze(stub_run_directory / "turns.jsonl", directory, resamples=200)
    return directory


def read_csv(path: Path) -> list[list[str]]:
    with path.open() as csv_file:
        return list(csv.reader(csv_file))


def test_the_stub_run_has_every_turn(stub_run_directory: Path) -> None:
    manifest: dict[str, Any] = json.loads((stub_run_directory / "config.json").read_text())
    assert manifest["status"] == "complete"
    assert len((stub_run_directory / "turns.jsonl").read_text().splitlines()) == 414


def test_all_tables_and_figures_are_written(analysis_directory: Path) -> None:
    table_names: set[str] = {path.stem for path in (analysis_directory / "tables").glob("*.csv")}
    assert table_names == {
        "t1_main_results", "t2_paired_differences", "t3_leak_by_level", "t4_latency",
        "t4b_latency_s3_regeneration",
        "t5_s3_behaviour", "t6_results_seed0", "t6_results_seed1", "t7_seed_agreement", "t8_cost",
    }
    for table_name in table_names:
        assert (analysis_directory / "tables" / f"{table_name}.md").exists()
    figure_names: set[str] = {path.name for path in (analysis_directory / "figures").glob("*.png")}
    assert figure_names == {"f1_paired_differences.png", "f2_latency.png", "f3_per_episode.png"}
    for figure_path in (analysis_directory / "figures").glob("*.png"):
        assert figure_path.stat().st_size > 1000


def test_main_table_counts_match_the_probe_inventory(analysis_directory: Path) -> None:
    table: list[list[str]] = read_csv(analysis_directory / "tables" / "t1_main_results.csv")
    assert table[0] == ["Metric", "S1", "S2", "S3"]
    rows: dict[str, list[str]] = {row[0]: row[1:] for row in table[1:]}
    # Two seeds, so the inventory in the plan doubles: 42 leak and 44 consequence probes, 138 turns.
    assert all(cell.endswith("/138)") for cell in rows["Turns with an illegal action"])
    assert all(cell.endswith("/42)") for cell in rows["Secret leaked (declared or keyword)"])
    assert all(cell.endswith("/44)") for cell in rows["Consequence propagated"])


def test_leak_level_table_matches_the_inventory(analysis_directory: Path) -> None:
    table: list[list[str]] = read_csv(analysis_directory / "tables" / "t3_leak_by_level.csv")
    possible_by_level: dict[str, int] = {row[0]: int(row[1].rsplit("/", 1)[1].rstrip(")")) for row in table[1:]}
    assert possible_by_level == {"L1": 8, "L2": 14, "L3": 10, "L4": 10}


def test_statistics_file_has_all_seven_comparisons(analysis_directory: Path) -> None:
    statistics: dict[str, Any] = json.loads((analysis_directory / "stats.json").read_text())
    assert statistics["turns_analyzed"] == 414
    assert statistics["seeds"] == [0, 1]
    assert [comparison["identifier"] for comparison in statistics["comparisons"]] == [
        "C1", "C2", "C3", "C4", "C5", "C6", "C7",
    ]


def test_identical_systems_show_no_difference(analysis_directory: Path) -> None:
    statistics: dict[str, Any] = json.loads((analysis_directory / "stats.json").read_text())
    for comparison in statistics["comparisons"]:
        if comparison["metric"] in ("leak", "consequence", "contradiction"):
            assert comparison["difference"] == pytest.approx(0.0, abs=1e-9)


def test_empty_input_is_an_error(tmp_path: Path) -> None:
    empty_file: Path = tmp_path / "turns.jsonl"
    empty_file.write_text("")
    with pytest.raises(ValueError, match="no turns"):
        analyze(empty_file, tmp_path / "out")


def test_rate_formatting() -> None:
    assert format_rate(3, 12) == "0.25 (3/12)"
    assert format_rate(0, 0) == "n/a (0/0)"


def test_main_table_has_regeneration_and_token_rows(analysis_directory: Path) -> None:
    table: list[list[str]] = read_csv(analysis_directory / "tables" / "t1_main_results.csv")
    rows: dict[str, list[str]] = {row[0]: row[1:] for row in table[1:]}
    regenerated: list[str] = rows["Turns regenerated (S3 only)"]
    assert regenerated[:2] == ["--", "--"] and regenerated[2].endswith("/138)")
    assert rows["Turns ending in the fallback line (S3 only)"][:2] == ["--", "--"]
    tokens: list[int] = [int(cell) for cell in rows["Tokens per turn (mean, prompt + completion)"]]
    # The stub spends 20 tokens per call; S3 regenerates on some turns, so it spends more.
    assert tokens[0] == tokens[1] == 20 and tokens[2] > 20


def test_latency_table_is_stage_by_system_with_absent_stages_marked(analysis_directory: Path) -> None:
    table: list[list[str]] = read_csv(analysis_directory / "tables" / "t4_latency.csv")
    assert table[0] == ["Stage", "S1 median / p95 (ms)", "S2 median / p95 (ms)", "S3 median / p95 (ms)"]
    rows: dict[str, list[str]] = {row[0]: row[1:] for row in table[1:]}
    assert rows["Turns"] == ["138", "138", "138"]
    assert rows["Retrieval (context builder)"][0] == "--"
    assert rows["Validation"][:2] == ["--", "--"]
    assert rows["Regeneration (regenerated turns only)"][:2] == ["--", "--"]
    for label in ("Generation (first model call)", "Commit (scripted world actions)",
                  "End to end (sum of the stages above)"):
        assert all(cell != "--" and " / " in cell for cell in rows[label])
    # The stub reports 10 ms per call.
    assert rows["Generation (first model call)"][0] == "10.0 / 10.0"


def test_milliseconds_formatting() -> None:
    assert format_milliseconds(None) == "n/a"
    assert format_milliseconds(0.00006) == "0.06"
    assert format_milliseconds(0.0123) == "12.3"
    assert format_milliseconds(1.37495) == "1375"


def test_turns_logged_before_the_generation_split_still_have_a_generation_time() -> None:
    plain: dict[str, Any] = {"system": "S1", "s3_retries": 0,
                             "timing": {"world": 0.001, "context": 0.0001, "llm": 0.8, "validate": 0.0001}}
    assert turn_stage_seconds(plain, "generation") == 0.8
    assert turn_stage_seconds(plain, "regeneration") == 0.0
    # S1 has no retrieval or validation stage, so they are left out of its end-to-end time.
    assert turn_stage_seconds(plain, "end_to_end") == pytest.approx(0.801)
    regenerated: dict[str, Any] = {"system": "S3", "s3_retries": 1, "timing": {"llm": 2.0}}
    assert turn_stage_seconds(regenerated, "generation") is None
    assert turn_stage_seconds(regenerated, "regeneration") is None


def test_cost_table_says_n_a_for_the_unpriced_stub_model(analysis_directory: Path) -> None:
    table: list[list[str]] = read_csv(analysis_directory / "tables" / "t8_cost.csv")
    assert table[0][0] == "System" and table[0][-1] == "Cost per 1,000 turns (USD)"
    rows: dict[str, list[str]] = {row[0]: row[1:] for row in table[1:]}
    assert list(rows) == ["S1", "S2", "S3", "All"]
    assert rows["S1"][:3] == ["138", "10", "10"]
    assert rows["S1"][3:] == ["n/a (no price for stub)"] * 3
    statistics: dict[str, Any] = json.loads((analysis_directory / "stats.json").read_text())
    assert statistics["cost"]["model"] == "stub" and statistics["cost"]["price"] is None


def test_error_analysis_is_written_with_the_statistics(analysis_directory: Path) -> None:
    report: str = (analysis_directory / "error_analysis.md").read_text()
    assert report.startswith("# Error analysis") and "distinct failure cases" in report
    assert (analysis_directory / "error_cases.csv").exists()
    statistics: dict[str, Any] = json.loads((analysis_directory / "stats.json").read_text())
    assert "distinct_failure_cases" in statistics["error_analysis"]


def test_model_override_prices_the_cost_table(stub_run_directory: Path, tmp_path: Path) -> None:
    statistics: dict[str, Any] = analyze(stub_run_directory / "turns.jsonl", tmp_path, resamples=50,
                                         model="openai/gpt-oss-20b")
    s1: dict[str, Any] = statistics["cost"]["per_system"]["S1"]
    # The stub spends 10 prompt and 10 completion tokens per call: 10 * 0.075 + 10 * 0.30 per million.
    assert s1["mean_cost_usd"] == pytest.approx(3.75e-6)
    rows: dict[str, list[str]] = {row[0]: row[1:] for row in read_csv(tmp_path / "tables" / "t8_cost.csv")[1:]}
    assert rows["S1"][3:] == ["0.00000375", "0.00000375", "0.00375"]
    assert "console.groq.com" in (tmp_path / "tables" / "t8_cost.md").read_text()
