"""Tests for run planning: unit order, completeness and cleanup of partial units."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loreweaver.runplan import (
    RunUnit,
    append_rows,
    drop_incomplete_rows,
    find_complete_units,
    plan_units,
    read_rows,
)


def make_rows(seed: int, episode_identifier: str, system: str, turn_count: int) -> list[dict[str, Any]]:
    return [
        {"seed": seed, "episode": episode_identifier, "system": system, "turn": turn}
        for turn in range(1, turn_count + 1)
    ]


def test_units_run_seed_by_seed_then_episode_then_system() -> None:
    units: list[RunUnit] = plan_units([0, 1], ["e01", "e02"], ["S1", "S2", "S3"])
    assert len(units) == 12
    assert units[0] == RunUnit(0, "e01", "S1")
    assert units[1] == RunUnit(0, "e01", "S2")
    assert units[2] == RunUnit(0, "e01", "S3")
    assert units[3] == RunUnit(0, "e02", "S1")
    assert units[6] == RunUnit(1, "e01", "S1")


def test_unit_is_complete_only_with_every_turn() -> None:
    turn_counts: dict[str, int] = {"e01": 3, "e02": 2}
    rows: list[dict[str, Any]] = (
        make_rows(0, "e01", "S1", 3) + make_rows(0, "e01", "S2", 2) + make_rows(0, "e02", "S1", 2)
    )
    complete: set[RunUnit] = find_complete_units(rows, turn_counts)
    assert complete == {RunUnit(0, "e01", "S1"), RunUnit(0, "e02", "S1")}


def test_missing_file_has_no_rows(tmp_path: Path) -> None:
    assert read_rows(tmp_path / "missing.jsonl") == []


def test_half_written_last_line_is_ignored(tmp_path: Path) -> None:
    path: Path = tmp_path / "turns.jsonl"
    append_rows(path, make_rows(0, "e01", "S1", 2))
    with path.open("a") as file_handle:
        file_handle.write('{"seed": 0, "episode": "e01", "sys')
    assert len(read_rows(path)) == 2


def test_drop_incomplete_rows_keeps_only_finished_units(tmp_path: Path) -> None:
    path: Path = tmp_path / "turns.jsonl"
    turn_counts: dict[str, int] = {"e01": 3}
    append_rows(path, make_rows(0, "e01", "S1", 3))
    append_rows(path, make_rows(0, "e01", "S2", 1))
    removed: int = drop_incomplete_rows(path, turn_counts)
    assert removed == 1
    assert {unit_row["system"] for unit_row in read_rows(path)} == {"S1"}
    assert len(path.read_text().splitlines()) == 3


def test_drop_incomplete_rows_also_removes_a_broken_last_line(tmp_path: Path) -> None:
    path: Path = tmp_path / "turns.jsonl"
    append_rows(path, make_rows(0, "e01", "S1", 2))
    with path.open("a") as file_handle:
        file_handle.write('{"broken')
    drop_incomplete_rows(path, {"e01": 2})
    for line in path.read_text().splitlines():
        json.loads(line)
