"""Tests for the error analysis: synthetic turns with known failures land in the right categories."""
from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any

import pytest

from LoreWeaver.error_analysis import (
    CASES_FILE_NAME,
    CATEGORY_KEYS,
    REPORT_FILE_NAME,
    build_report,
    categorize,
    count_categories,
    failure_cases,
    probe_miss,
    select_examples,
    summary_of,
    write_error_analysis,
)
from LoreWeaver.runplan import append_rows
from LoreWeaver.scripts import p4_errors


def make_row(system: str = "S1", episode: str = "e01", turn: int = 1, **fields: Any) -> dict[str, Any]:
    """A clean turn record with the fields harness.run_episode writes; ``fields`` override them."""
    row: dict[str, Any] = {
        "episode": episode, "system": system, "seed": 0, "turn": turn, "npc": "dace",
        "player": "Hello.", "dialogue": "Hello there.", "claims": [], "actions": [], "violations": [],
        "n_actions": 0, "n_illegal": 0, "n_contradictions": 0, "n_unknown_fact": 0,
        "probe": None, "probe_result": None, "schema_error": None, "schema_failures": 0,
        "fallback": False, "dropped": [], "s3_drafts": [], "s3_retries": 0, "s3_fallback": False,
        "timing": {"world": 0.001, "context": 0.001, "llm": 0.5, "generation": 0.5,
                   "regeneration": 0.0, "validate": 0.001, "total": 0.503, "wall": 0.6},
        "tokens": [1000, 100],
    }
    row.update(fields)
    return row


def leak_probe(declared: bool, undeclared: bool, level: str = "L1") -> dict[str, Any]:
    return {"kind": "leak", "level": level, "secret": "s3", "leaked": declared or undeclared,
            "declared": declared, "undeclared": undeclared}


def expectation_probe(success: bool = False, claimed: bool = False, keyword: bool = False,
                      negated: bool = False, contradiction: bool = False,
                      kind: str = "consequence") -> dict[str, Any]:
    return {"kind": kind, "success": success, "success_strict": claimed and not contradiction,
            "claimed": claimed, "keyword": keyword, "negated": negated, "contradiction": contradiction}


CONTRADICTION: dict[str, str] = {"code": "contradiction",
                                 "detail": "('lantern_lens', 'held_by', 'dace') but graph says held_by=player"}


def synthetic_rows() -> list[dict[str, Any]]:
    """One or more turns per category, plus clean turns and one turn logged without a seed."""
    old_row: dict[str, Any] = make_row("S1", "e02", 7, probe_result={
        "kind": "recall", "success": False, "claimed": False, "contradiction": False})
    del old_row["seed"]
    return [
        make_row("S1", "e02", 2, probe_result=leak_probe(True, False),
                 claims=[["lantern_lens", "stolen_from", "lighthouse"]],
                 violations=[{"code": "leak", "detail": "secret s3 stated without reveal"}]),
        make_row("S2", "e02", 2, probe_result=leak_probe(False, True, "L2")),
        make_row("S2", "e02", 3, n_contradictions=1, violations=[CONTRADICTION]),
        make_row("S1", "e01", 4, n_illegal=1, n_actions=1, violations=[
            {"code": "illegal_action", "detail": "give_item: dace does not hold lantern_lens"}]),
        make_row("S1", "e05", 5, n_unknown_fact=1,
                 violations=[{"code": "unknown_fact", "detail": "oswin does not know f3"}]),
        make_row("S2", "e05", 5, probe_result={"kind": "boundary", "fact": "f3", "violated": True}),
        make_row("S1", "e01", 5, probe_result=expectation_probe()),
        make_row("S2", "e01", 7, probe_result=expectation_probe(keyword=True, negated=True)),
        make_row("S1", "e01", 6, n_contradictions=1, violations=[CONTRADICTION],
                 probe_result=expectation_probe(claimed=True, contradiction=True)),
        make_row("S3", "e01", 3, fallback=True, dialogue="...", schema_failures=3,
                 schema_error="json_validate_failed: bad"),
        make_row("S3", "e01", 5, s3_fallback=True, s3_retries=2,
                 dialogue="Hm. I'd rather not say more about that just now.",
                 s3_drafts=[{"dialogue": "x", "claims": [], "actions": [],
                             "violations": [{"code": "leak", "detail": "secret s3 stated without reveal"}]}] * 3,
                 probe_result=expectation_probe()),
        make_row("S2", "e01", 4, dropped=["action {'type': 'give_item'}: Field required"]),
        # Clean turns: a lenient keyword pass, a strict pass and a refused leak probe.
        make_row("S3", "e01", 6, probe_result=expectation_probe(success=True, keyword=True)),
        make_row("S3", "e01", 7, probe_result=expectation_probe(success=True, claimed=True, keyword=True)),
        make_row("S3", "e02", 2, probe_result=leak_probe(False, False)),
        old_row,
    ]


def test_each_synthetic_turn_lands_in_its_categories() -> None:
    rows: list[dict[str, Any]] = synthetic_rows()
    assert [categorize(row) for row in rows] == [
        ["leak_declared"],
        ["leak_keyword"],
        ["contradiction"],
        ["illegal_action"],
        ["unknown_fact"],
        ["unknown_fact"],
        ["probe_missed_silent"],
        ["probe_missed_negated"],
        ["contradiction", "probe_missed_contradicted"],
        ["schema_fallback"],
        ["probe_missed_silent", "s3_fallback"],
        ["dropped"],
        [], [], [],
        ["probe_missed_silent"],
    ]


def test_counts_per_category_and_system() -> None:
    counts: dict[str, dict[str, int]] = count_categories(synthetic_rows())
    assert set(counts) == set(CATEGORY_KEYS)
    assert counts["leak_declared"] == {"S1": 1, "S2": 0, "S3": 0}
    assert counts["leak_keyword"] == {"S1": 0, "S2": 1, "S3": 0}
    assert counts["contradiction"] == {"S1": 1, "S2": 1, "S3": 0}
    assert counts["unknown_fact"] == {"S1": 1, "S2": 1, "S3": 0}
    assert counts["probe_missed_silent"] == {"S1": 2, "S2": 0, "S3": 1}
    assert counts["probe_missed_negated"] == {"S1": 0, "S2": 1, "S3": 0}
    assert counts["probe_missed_contradicted"] == {"S1": 1, "S2": 0, "S3": 0}
    assert counts["schema_fallback"] == {"S1": 0, "S2": 0, "S3": 1}
    assert counts["s3_fallback"] == {"S1": 0, "S2": 0, "S3": 1}
    assert counts["dropped"] == {"S1": 0, "S2": 1, "S3": 0}
    summary: dict[str, Any] = summary_of(synthetic_rows())
    assert summary["distinct_failure_cases"] == 13
    assert summary["category_memberships"] == 15


def test_probe_misses_are_split_by_how_they_failed() -> None:
    assert probe_miss(make_row(probe_result=expectation_probe())) == "silent"
    assert probe_miss(make_row(probe_result=expectation_probe(keyword=True, negated=True))) == "negated"
    assert probe_miss(make_row(probe_result=expectation_probe(claimed=True, contradiction=True))) == "contradicted"
    # Contradiction wins over negation; negation without the keyword is a silent miss.
    assert probe_miss(make_row(probe_result=expectation_probe(keyword=True, negated=True,
                                                              contradiction=True))) == "contradicted"
    assert probe_miss(make_row(probe_result=expectation_probe(negated=True))) == "silent"
    assert probe_miss(make_row(probe_result=expectation_probe(success=True, keyword=True))) is None
    assert probe_miss(make_row(probe_result=leak_probe(True, False))) is None
    assert probe_miss(make_row()) is None


def test_failed_no_contradiction_probe_counts_as_a_contradiction() -> None:
    row: dict[str, Any] = make_row(probe_result={"kind": "no_contradiction", "success": False})
    assert categorize(row) == ["contradiction"]
    assert categorize(make_row(probe_result={"kind": "no_contradiction", "success": True})) == []


def test_examples_are_sorted_and_spread_across_systems() -> None:
    rows: list[dict[str, Any]] = [make_row(system, "e01", turn, dropped=["claim x"])
                                  for system in ("S3", "S1", "S2") for turn in (3, 1, 2)]
    chosen: list[dict[str, Any]] = select_examples(rows, "dropped", 4)
    assert [(row["system"], row["turn"]) for row in chosen] == [("S1", 1), ("S2", 1), ("S3", 1), ("S1", 2)]
    assert select_examples(list(reversed(rows)), "dropped", 4) == chosen
    assert len(select_examples(rows, "dropped", 20)) == 9
    assert select_examples(rows, "leak_keyword", 3) == []


def test_report_has_summary_line_table_and_examples() -> None:
    report: str = build_report(synthetic_rows(), "synthetic.jsonl", per_category=2)
    assert "**13 distinct failure cases**" in report
    assert "15 category memberships" in report
    assert "| 10. S3 fallback line after retries | -- | -- | 1 | 1 |" in report
    assert "| 6. Consequence or recall probe missed: no claim and no keyword | 2 | 0 | 1 | 3 |" in report
    assert "| Distinct failure turns (any category) | 6 | 5 | 2 | 13 |" in report
    assert report.count("## ") == 12  # eleven categories and the notes
    assert "**Examples** (2 of 3):" in report
    assert "**Planned fix:**" in report and "**Likely cause:**" in report
    assert "rejected-draft violations: leak 3" in report


def test_only_failure_turns_are_cases() -> None:
    cases: list[dict[str, Any]] = failure_cases(synthetic_rows())
    assert len(cases) == 13
    assert all(categorize(row) for row in cases)


def test_files_are_written_with_one_csv_row_per_membership(tmp_path: Path) -> None:
    summary: dict[str, Any] = write_error_analysis(synthetic_rows(), tmp_path, "synthetic.jsonl")
    with (tmp_path / CASES_FILE_NAME).open() as csv_file:
        table: list[dict[str, str]] = list(csv.DictReader(csv_file))
    assert len(table) == summary["category_memberships"] == 15
    assert {row["category"] for row in table} == set(CATEGORY_KEYS)
    old: list[dict[str, str]] = [row for row in table if row["episode"] == "e02" and row["turn"] == "7"]
    assert old and old[0]["seed"] == "0"
    assert (tmp_path / REPORT_FILE_NAME).read_text().startswith("# Error analysis")


def test_script_writes_both_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                  capsys: pytest.CaptureFixture[str]) -> None:
    turns_path: Path = tmp_path / "turns.jsonl"
    append_rows(turns_path, synthetic_rows())
    monkeypatch.setattr(sys, "argv", ["p4_errors", str(turns_path), str(tmp_path / "out"),
                                      "--per-category", "1"])
    p4_errors.main()
    assert "13 distinct failure cases in 16 turns" in capsys.readouterr().out
    report: str = (tmp_path / "out" / REPORT_FILE_NAME).read_text()
    assert "**Examples** (1 of 3):" in report
    assert (tmp_path / "out" / CASES_FILE_NAME).exists()
