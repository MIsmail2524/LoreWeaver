"""Planning and bookkeeping for a run: which units exist and which are finished.

A unit is one episode played by one system with one seed. Units are the smallest
piece of work a run keeps or discards, so a stopped run can resume by skipping
the units that are already complete in ``turns.jsonl``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RunUnit:
    """One episode played by one system with one seed."""
    seed: int
    episode_identifier: str
    system: str


def plan_units(seeds: list[int], episode_identifiers: list[str], systems: list[str]) -> list[RunUnit]:
    """All units in run order: seed by seed, and within a seed episode by episode.

    The three systems play each episode back to back, so a run that stops early
    still has complete, paired S1/S2/S3 data for every finished episode.
    """
    units: list[RunUnit] = []
    for seed in seeds:
        for episode_identifier in episode_identifiers:
            for system in systems:
                units.append(RunUnit(seed, episode_identifier, system))
    return units


def unit_of_row(row: dict[str, Any]) -> RunUnit:
    """The unit a stored turn record belongs to."""
    return RunUnit(row["seed"], row["episode"], row["system"])


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Stored turn records. A half-written last line is ignored."""
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def append_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    """Add turn records to the end of the file."""
    with path.open("a") as file_handle:
        for row in rows:
            file_handle.write(f"{json.dumps(row)}\n")


def find_complete_units(rows: list[dict[str, Any]], turn_counts: dict[str, int]) -> set[RunUnit]:
    """Units whose stored turns number exactly the turns in their episode."""
    stored_counts: dict[RunUnit, int] = {}
    for row in rows:
        unit: RunUnit = unit_of_row(row)
        stored_counts[unit] = stored_counts.get(unit, 0) + 1
    return {
        unit for unit, count in stored_counts.items()
        if count == turn_counts.get(unit.episode_identifier)
    }


def drop_incomplete_rows(path: Path, turn_counts: dict[str, int]) -> int:
    """Rewrite the file without the turns of unfinished units; returns rows removed.
    Rows of episodes that are not in ``turn_counts`` are left alone: they belong to
    another invocation, and a refused resume must not delete them."""
    if not path.exists():
        return 0
    rows: list[dict[str, Any]] = read_rows(path)
    complete: set[RunUnit] = find_complete_units(rows, turn_counts)
    kept: list[dict[str, Any]] = [row for row in rows
                                  if unit_of_row(row) in complete or row["episode"] not in turn_counts]
    path.write_text("".join(f"{json.dumps(row)}\n" for row in kept))
    return len(rows) - len(kept)
