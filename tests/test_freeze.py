"""Tests for the freeze manifest."""
from __future__ import annotations

from pathlib import Path

from LoreWeaver.freeze import check_freeze, write_freeze
from LoreWeaver.scripts.p8_freeze import main

ROOT: Path = Path(__file__).resolve().parents[1]


def make_run(directory: Path) -> Path:
    directory.mkdir()
    (directory / "turns.jsonl").write_text("one\n")
    (directory / "manifest.json").write_text("{}")
    return directory


def test_unchanged_results_pass(tmp_path: Path) -> None:
    run_directory: Path = make_run(tmp_path / "run")
    freeze: dict = write_freeze(run_directory, ROOT)
    assert "turns.jsonl" in freeze["files"] and "inputs/world/a4_world.yaml" in freeze["files"]
    assert check_freeze(run_directory, ROOT) == []


def test_edits_additions_and_removals_are_reported(tmp_path: Path) -> None:
    run_directory: Path = make_run(tmp_path / "run")
    write_freeze(run_directory, ROOT)
    (run_directory / "turns.jsonl").write_text("two\n")
    (run_directory / "extra.txt").write_text("x")
    (run_directory / "manifest.json").unlink()
    assert check_freeze(run_directory, ROOT) == ["missing: manifest.json", "new: extra.txt", "changed: turns.jsonl"]


def test_command_exit_codes(tmp_path: Path) -> None:
    run_directory: Path = make_run(tmp_path / "run")
    assert main(["--run", str(run_directory), "--repository", str(ROOT)]) == 0
    assert main(["--run", str(run_directory), "--repository", str(ROOT), "--check"]) == 0
    (run_directory / "turns.jsonl").write_text("changed")
    assert main(["--run", str(run_directory), "--repository", str(ROOT), "--check"]) == 1
