"""Tests for the run quality checks and the p4_qc script."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from stub_language_model import StubLanguageModel

from LoreWeaver.harness import run
from LoreWeaver.quality import (
    check_clean_code,
    check_ground_truth,
    check_manifest_complete,
    check_probe_results,
    check_rescored_matches,
    check_single_configuration,
    check_turn_counts,
    failed_findings,
    report_failures,
)
from LoreWeaver.runplan import read_rows

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a3_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a3_episodes.yaml")
SCRIPT_MODULE: str = "LoreWeaver.scripts.p4_qc"

SMALL_EPISODES: list[dict[str, Any]] = [
    {"id": "e01", "turns": [{"probe": {"kind": "recall"}}, {}]},
]


def make_rows(system: str = "S1", seed: int = 0, count: int = 2) -> list[dict[str, Any]]:
    return [{"system": system, "seed": seed, "episode": "e01", "turn": turn} for turn in range(1, count + 1)]


def test_manifest_must_be_complete() -> None:
    assert check_manifest_complete({"status": "complete"}).passed
    finding = check_manifest_complete({"status": "incomplete", "incomplete": "daily quota exceeded"})
    assert not finding.passed and "quota" in finding.detail


def test_turn_counts_pass_when_every_unit_is_whole() -> None:
    assert check_turn_counts(make_rows(), SMALL_EPISODES, ["S1"], [0]).passed


def test_turn_counts_fail_for_missing_and_unexpected_units() -> None:
    assert not check_turn_counts(make_rows(count=1), SMALL_EPISODES, ["S1"], [0]).passed
    assert not check_turn_counts(make_rows() + make_rows(system="S9"), SMALL_EPISODES, ["S1"], [0]).passed
    assert not check_turn_counts(make_rows(), SMALL_EPISODES, ["S1", "S2"], [0]).passed


def test_single_configuration_needs_one_model_and_one_prompt_version() -> None:
    manifest: dict[str, Any] = {"model": "model-a", "prompt_version": "p3.3"}
    good: list[dict[str, Any]] = [{"model": "model-a", "prompt_version": "p3.3"}] * 3
    assert check_single_configuration(manifest, good).passed
    mixed_models: list[dict[str, Any]] = good + [{"model": "model-b", "prompt_version": "p3.3"}]
    assert not check_single_configuration(manifest, mixed_models).passed
    mixed_prompts: list[dict[str, Any]] = good + [{"model": "model-a", "prompt_version": "p3.2"}]
    assert not check_single_configuration(manifest, mixed_prompts).passed
    assert not check_single_configuration(manifest, []).passed


def test_uncommitted_changes_fail_the_clean_code_check() -> None:
    assert check_clean_code({"git_has_uncommitted_changes": False, "git_commit": "abc1234"}).passed
    assert not check_clean_code({"git_has_uncommitted_changes": True}).passed


def test_every_scripted_probe_needs_a_result() -> None:
    rows: list[dict[str, Any]] = make_rows()
    assert not check_probe_results(rows, SMALL_EPISODES).passed
    rows[0]["probe_result"] = {"kind": "recall", "success": True}
    assert check_probe_results(rows, SMALL_EPISODES).passed


def test_ground_truth_errors_fail_the_check() -> None:
    rows: list[dict[str, Any]] = make_rows()
    assert check_ground_truth(rows).passed
    rows[1]["ground_truth_errors"] = ["item not where expected"]
    assert not check_ground_truth(rows).passed


def test_failure_report_is_informational() -> None:
    rows: list[dict[str, Any]] = make_rows()
    rows[0]["fallback"] = True
    finding = report_failures(rows, ["S1"])
    assert finding.passed and "1 fallbacks" in finding.detail


def test_rescoring_must_reproduce_stored_scores() -> None:
    rows: list[dict[str, Any]] = [{**row, "n_illegal": 0, "n_contradictions": 0, "n_unknown_fact": 0,
                                   "probe_result": None} for row in make_rows()]
    assert check_rescored_matches(rows, [dict(row) for row in rows]).passed
    changed: list[dict[str, Any]] = [dict(row) for row in rows]
    changed[1]["n_contradictions"] = 1
    finding = check_rescored_matches(rows, changed)
    assert not finding.passed and "n_contradictions" in finding.detail
    assert not check_rescored_matches(rows, changed[:1]).passed


def test_failed_findings_are_filtered() -> None:
    findings = [check_manifest_complete({"status": "complete"}), check_manifest_complete({"status": "x"})]
    assert len(failed_findings(findings)) == 1


@pytest.fixture
def stub_run_directory(tmp_path: Path) -> Path:
    """A small finished stub run with the call log a real run would have."""
    directory: Path = tmp_path / "run"
    stub: StubLanguageModel = StubLanguageModel()
    run(EPISODES, WORLD, ["S1", "S2", "S3"], [0], lambda seed, log_path: stub,
        only=["e01", "e02"], output_directory=directory)
    manifest: dict[str, Any] = json.loads((directory / "config.json").read_text())
    manifest["git_has_uncommitted_changes"] = False  # the checkout under test may be mid-edit
    (directory / "config.json").write_text(json.dumps(manifest))
    call = {"model": manifest["model"], "prompt_version": manifest["prompt_version"]}
    (directory / "calls.jsonl").write_text("".join(f"{json.dumps(call)}\n" for row in range(5)))
    return directory


def run_script(directory: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", SCRIPT_MODULE, str(directory)], capture_output=True,
                          text=True, cwd=ROOT)


def test_script_passes_on_a_good_run(stub_run_directory: Path) -> None:
    result: subprocess.CompletedProcess = run_script(stub_run_directory)
    assert result.returncode == 0, result.stdout
    assert "8 of 8 checks passed" in result.stdout


def test_script_fails_when_a_turn_is_missing(stub_run_directory: Path) -> None:
    turns_path: Path = stub_run_directory / "turns.jsonl"
    rows: list[dict[str, Any]] = read_rows(turns_path)
    turns_path.write_text("".join(f"{json.dumps(row)}\n" for row in rows[:-1]))
    result: subprocess.CompletedProcess = run_script(stub_run_directory)
    assert result.returncode == 1
    assert "[FAIL] turn counts" in result.stdout
