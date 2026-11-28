"""Tests for run control: order, manifest at start, resume, token guard, error handling."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from loreweaver.harness import run
from loreweaver.llm import CallRecord, DailyQuotaExceeded
from loreweaver.runplan import RunUnit, read_rows, unit_of_row
from loreweaver.schemas import Claim, Proposal

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a3_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a3_episodes.yaml")
TOKENS_PER_CALL: int = 20
TURNS_IN_E01: int = 7


class StubLanguageModel:
    """Harmless NPC that can fail or run out of quota on chosen call numbers."""

    temperature: float = 0.0
    reasoning_effort: str | None = None

    def __init__(self, model: str = "stub", failing_calls: set[int] | None = None,
                 quota_after_calls: int | None = None, on_first_call: Callable[[], None] | None = None):
        self.model: str = model
        self.failing_calls: set[int] = failing_calls or set()
        self.quota_after_calls: int | None = quota_after_calls
        self.on_first_call: Callable[[], None] | None = on_first_call
        self.call_count: int = 0

    def propose(self, system: str, messages: list[dict], npc: str,
                prompt_version: str) -> tuple[Proposal, CallRecord]:
        self.call_count += 1
        if self.call_count == 1 and self.on_first_call is not None:
            self.on_first_call()
        if self.quota_after_calls is not None and self.call_count > self.quota_after_calls:
            raise DailyQuotaExceeded("tokens per day (TPD)")
        if self.call_count in self.failing_calls:
            raise RuntimeError(f"injected failure on call {self.call_count}")
        record: CallRecord = CallRecord(
            self.model, prompt_version, 0, 0.0, 0.01, TOKENS_PER_CALL // 2, TOKENS_PER_CALL // 2, "{}"
        )
        claims: list[Claim] = [Claim(subject="lantern_lens", relation="held_by", object="dace")]
        return Proposal(npc=npc, dialogue="Hello there.", claims=claims), record


def run_with(language_model: StubLanguageModel, output_directory: Path, **options: Any) -> Path:
    """Run e01 and e02 on S1 and S2 for seeds 0 and 1 unless options say otherwise."""
    settings: dict[str, Any] = {
        "systems": ["S1", "S2"], "seeds": [0], "only": ["e01", "e02"], "output_directory": output_directory,
    }
    settings.update(options)
    return run(EPISODES, WORLD, settings.pop("systems"), settings.pop("seeds"),
               lambda seed, log_path: language_model, **settings)


def read_manifest(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "config.json").read_text())


def test_units_run_episode_by_episode_with_all_systems_together(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(), directory, systems=["S1", "S2", "S3"], only=["e01", "e02"])
    order: list[RunUnit] = []
    for row in read_rows(directory / "turns.jsonl"):
        unit: RunUnit = unit_of_row(row)
        if not order or order[-1] != unit:
            order.append(unit)
    assert [unit.system for unit in order[:3]] == ["S1", "S2", "S3"]
    assert {unit.episode_identifier for unit in order[:3]} == {"e01"}
    assert {unit.episode_identifier for unit in order[3:]} == {"e02"}


def test_manifest_exists_while_the_run_is_still_going(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    seen: dict[str, Any] = {}

    def look_at_manifest() -> None:
        seen.update(read_manifest(directory))

    run_with(StubLanguageModel(on_first_call=look_at_manifest), directory)
    assert seen["status"] == "running"
    assert seen["model"] == "stub" and seen["seeds"] == [0]
    assert len(seen["world_checksum"]) == 64
    assert read_manifest(directory)["status"] == "complete"


def test_finished_manifest_counts_tokens_and_lists_no_missing_units(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(), directory)
    manifest: dict[str, Any] = read_manifest(directory)
    expected_turns: int = 2 * 2 * TURNS_IN_E01
    assert manifest["status"] == "complete" and manifest["incomplete"] is None
    assert manifest["missing_units"] == []
    assert manifest["tokens_used_total"] == expected_turns * TOKENS_PER_CALL
    assert len(read_rows(directory / "turns.jsonl")) == expected_turns


def test_quota_stop_leaves_only_whole_units_and_resume_finishes_the_rest(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    stopped_model: StubLanguageModel = StubLanguageModel(quota_after_calls=10)
    run_with(stopped_model, directory)
    stopped_manifest: dict[str, Any] = read_manifest(directory)
    assert stopped_manifest["status"] == "incomplete"
    assert "daily quota" in stopped_manifest["incomplete"]
    assert len(read_rows(directory / "turns.jsonl")) == TURNS_IN_E01  # only the finished unit

    resumed_model: StubLanguageModel = StubLanguageModel()
    run_with(resumed_model, directory, resume=True)
    rows: list[dict] = read_rows(directory / "turns.jsonl")
    unit_counts: Counter = Counter(unit_of_row(row) for row in rows)
    assert len(unit_counts) == 4 and set(unit_counts.values()) == {TURNS_IN_E01}
    assert resumed_model.call_count == 3 * TURNS_IN_E01  # the finished unit was not redone
    assert read_manifest(directory)["status"] == "complete"


def test_existing_results_are_not_overwritten_without_resume(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(), directory)
    with pytest.raises(ValueError, match="resume"):
        run_with(StubLanguageModel(), directory)


def test_resume_refuses_a_different_model(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(quota_after_calls=10), directory)
    with pytest.raises(ValueError, match="model"):
        run_with(StubLanguageModel(model="other-model"), directory, resume=True)


def test_resume_refuses_a_different_selection_of_episodes(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(quota_after_calls=10), directory)
    with pytest.raises(ValueError, match="episodes"):
        run_with(StubLanguageModel(), directory, resume=True, only=["e01"])


def test_token_limit_stops_between_units_and_resume_continues(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    unit_tokens: int = TURNS_IN_E01 * TOKENS_PER_CALL
    limited_model: StubLanguageModel = StubLanguageModel()
    run_with(limited_model, directory, token_limit=2 * unit_tokens)
    manifest: dict[str, Any] = read_manifest(directory)
    assert "token limit" in manifest["incomplete"]
    assert manifest["tokens_used_this_invocation"] == 2 * unit_tokens
    assert len(read_rows(directory / "turns.jsonl")) == 2 * TURNS_IN_E01

    run_with(StubLanguageModel(), directory, resume=True)
    assert read_manifest(directory)["status"] == "complete"


def test_a_failed_unit_is_retried_once_and_then_succeeds(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(failing_calls={1}), directory)
    errors: list[dict] = read_rows(directory / "errors.jsonl")
    assert len(errors) == 1 and errors[0]["attempt"] == 1
    assert read_manifest(directory)["status"] == "complete"


def test_a_unit_that_keeps_failing_is_skipped_and_reported(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(failing_calls={1, 2}), directory)
    errors: list[dict] = read_rows(directory / "errors.jsonl")
    assert [error["attempt"] for error in errors] == [1, 2]
    manifest: dict[str, Any] = read_manifest(directory)
    assert manifest["status"] == "incomplete"
    assert manifest["missing_units"] == [{"seed": 0, "episode_identifier": "e01", "system": "S1"}]
    assert "failed" in manifest["incomplete"]
    assert len(read_rows(directory / "turns.jsonl")) == 3 * TURNS_IN_E01  # the other units ran on


def test_every_seed_gets_its_own_event_log(tmp_path: Path) -> None:
    directory: Path = tmp_path / "run"
    run_with(StubLanguageModel(), directory, seeds=[0, 1], systems=["S1"], only=["e01"])
    log_names: set[str] = {path.name for path in directory.glob("*_events.jsonl")}
    assert log_names == {"e01_S1_seed0_events.jsonl", "e01_S1_seed1_events.jsonl"}


def test_command_line_rejects_resume_without_an_output_directory() -> None:
    from loreweaver.cli import main

    with pytest.raises(SystemExit, match="--out"):
        main(["run", "--resume"])
