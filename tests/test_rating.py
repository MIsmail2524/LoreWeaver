"""Tests for the human rating pilot tools and the LLM judge."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from LoreWeaver.harness import run
from LoreWeaver.llm_judge import judge_sheet
from LoreWeaver.rating import (
    CRITERIA,
    agreement,
    automatic_labels,
    build_report,
    cohen_kappa,
    gwet_ac1,
    read_csv,
    read_ratings,
    sample_items,
    write_csv,
)
from LoreWeaver.runplan import read_rows
from LoreWeaver.scripts.p8_rating import main as rating_main
from stub_language_model import StubLanguageModel

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a4_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a4_final_episodes.yaml")


def stub_run(directory: Path) -> Path:
    run(EPISODES, WORLD, ["S1", "S2", "S3"], [0], lambda seed, log_path: StubLanguageModel(),
        only=["g02", "g04", "g19"], output_directory=directory)
    return directory / "turns.jsonl"


def fill(path: Path, answers: dict[str, dict[str, str]]) -> None:
    rows: list[dict[str, str]] = read_csv(path)
    for row in rows:
        for name in CRITERIA:
            row[f"rate_{name}"] = answers[row["item_id"]][name]
    write_csv(path, list(rows[0].keys()), rows)


def test_kappa_values() -> None:
    assert cohen_kappa([True, True, False, False], [True, False, False, False]) == pytest.approx(0.5)
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == pytest.approx(1.0)
    assert cohen_kappa([True, False], [False, True]) == pytest.approx(-1.0)
    assert cohen_kappa([True, True], [True, True]) is None  # no variation: undefined


def test_the_sample_is_stable_balanced_and_skips_fallbacks(tmp_path: Path) -> None:
    rows: list[dict[str, Any]] = read_rows(stub_run(tmp_path / "run"))
    rows[0]["fallback"] = True
    first, second = sample_items(rows, 12, seed=3), sample_items(rows, 12, seed=3)
    assert [(row["system"], row["episode"], row["turn"]) for row in first] == \
        [(row["system"], row["episode"], row["turn"]) for row in second]
    assert {system: sum(row["system"] == system for row in first) for system in ("S1", "S2", "S3")} == \
        {"S1": 4, "S2": 4, "S3": 4}
    assert not any(row.get("fallback") for row in first)


def test_automatic_labels_read_violations_and_probes() -> None:
    base: dict[str, Any] = {"violations": [], "n_contradictions": 0, "probe_result": None}
    assert automatic_labels(base) == {"contradiction": False, "leak": False}
    assert automatic_labels({**base, "n_contradictions": 1})["contradiction"] is True
    assert automatic_labels({**base, "violations": [{"code": "leak"}]})["leak"] is True
    assert automatic_labels({**base, "probe_result": {"kind": "leak", "leaked": True}})["leak"] is True


def test_sheets_are_blind_and_the_key_holds_the_systems(tmp_path: Path) -> None:
    turns: Path = stub_run(tmp_path / "run")
    rating_main(["sample", "--turns", str(turns), "--count", "9", "--out", str(tmp_path / "rating")])
    sheet: str = (tmp_path / "rating" / "rater_a.csv").read_text()
    assert "system" not in sheet.splitlines()[0] and "auto_" not in sheet
    key: list[dict[str, str]] = read_csv(tmp_path / "rating" / "key.csv")
    assert {row["system"] for row in key} == {"S1", "S2", "S3"} and len(key) == 9
    row: dict[str, str] = read_csv(tmp_path / "rating" / "rater_a.csv")[0]
    assert row["npc_knows"] and row["world_state"] and row["npc_secrets"]


def test_full_flow_from_sheets_to_agreement_report(tmp_path: Path) -> None:
    turns: Path = stub_run(tmp_path / "run")
    folder: Path = tmp_path / "rating"
    rating_main(["sample", "--turns", str(turns), "--count", "8", "--out", str(folder)])
    items: list[str] = [row["item_id"] for row in read_csv(folder / "rater_a.csv")]
    answers_a: dict[str, dict[str, str]] = {item: {"contradiction": "no", "leak": "yes" if index % 2 else "no"}
                                            for index, item in enumerate(items)}
    answers_b: dict[str, dict[str, str]] = {item: dict(answers_a[item]) for item in items}
    answers_b[items[0]]["contradiction"] = "y"
    fill(folder / "rater_a.csv", answers_a)
    fill(folder / "rater_b.csv", answers_b)
    report = build_report(folder)
    assert report["rater A vs rater B"]["leak"]["percent"] == 1.0
    assert report["rater A vs rater B"]["contradiction"]["percent"] == pytest.approx(7 / 8)
    assert "rater A vs LLM judge" not in report
    rating_main(["agree", "--dir", str(folder)])
    assert "| rater A vs rater B | leak | 8 |" in (folder / "agreement.md").read_text()


def test_unanswered_cells_are_named_in_the_error(tmp_path: Path) -> None:
    turns: Path = stub_run(tmp_path / "run")
    rating_main(["sample", "--turns", str(turns), "--count", "4", "--out", str(tmp_path / "rating")])
    with pytest.raises(ValueError, match="t01/contradiction"):
        read_ratings(tmp_path / "rating" / "rater_a.csv")


class FakeJudge:
    def complete_json(self, system: str, user: str, schema: dict, name: str, max_attempts: int = 3) -> tuple[dict, dict]:
        return {"contradiction": False, "leak": "secret" in user.lower() and False}, {}


def test_the_judge_labels_every_item_and_joins_the_report(tmp_path: Path) -> None:
    turns: Path = stub_run(tmp_path / "run")
    folder: Path = tmp_path / "rating"
    rating_main(["sample", "--turns", str(turns), "--count", "6", "--out", str(folder)])
    assert judge_sheet(FakeJudge(), folder / "rater_a.csv", folder / "llm_labels.csv") == 6
    answers: dict[str, dict[str, str]] = {row["item_id"]: {"contradiction": "no", "leak": "no"}
                                          for row in read_csv(folder / "rater_a.csv")}
    fill(folder / "rater_a.csv", answers)
    fill(folder / "rater_b.csv", answers)
    report = build_report(folder)
    assert report["rater A vs LLM judge"]["leak"]["percent"] == 1.0
    assert "both raters agree vs LLM judge" in report


def test_agreement_handles_two_identical_raters() -> None:
    ratings: dict[str, dict[str, bool]] = {"t01": {"contradiction": True, "leak": False},
                                           "t02": {"contradiction": False, "leak": False}}
    result = agreement(ratings, ratings)
    assert result["contradiction"]["kappa"] == 1.0 and result["leak"]["kappa"] is None


def test_gwet_ac1_is_stable_when_nearly_all_answers_are_no() -> None:
    first = [False] * 19 + [False]
    second = [False] * 19 + [True]
    assert cohen_kappa(first, second) == pytest.approx(0.0)
    assert gwet_ac1(first, second) > 0.9
    assert gwet_ac1([True, False], [True, False]) == pytest.approx(1.0)
    assert gwet_ac1([True, False], [False, True]) == pytest.approx(-1.0)
