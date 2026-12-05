"""Tests for the side-by-side latency table."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.harness import run
from LoreWeaver.latency_compare import latency_table, load_run
from LoreWeaver.scripts.p8_latency_compare import main as compare_main
from stub_language_model import StubLanguageModel

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a4_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a4_final_episodes.yaml")


def make_run(directory: Path) -> Path:
    run(EPISODES, WORLD, ["S1", "S3"], [0], lambda seed, log_path: StubLanguageModel(), only=["g04"],
        output_directory=directory)
    return directory


def test_table_has_one_column_per_run_and_the_s3_stages(tmp_path: Path) -> None:
    first, second = make_run(tmp_path / "a"), make_run(tmp_path / "b")
    table: str = latency_table({"hosted": load_run(first, "S3"), "local": load_run(second, "S3")}, "S3")
    lines: list[str] = table.splitlines()
    assert lines[0] == "| | hosted | local |"
    assert any("provider / model" in line and "stub" in line for line in lines)
    assert any(line.startswith("| turns | 8 | 8 |") for line in lines)
    assert any("regeneration" in line.lower() for line in lines)
    assert all(line.count("|") == 4 for line in lines)


def test_s1_has_no_validation_stage(tmp_path: Path) -> None:
    directory: Path = make_run(tmp_path / "a")
    s1: str = latency_table({"x": load_run(directory, "S1")}, "S1")
    s3: str = latency_table({"x": load_run(directory, "S3")}, "S3")
    assert len(s1.splitlines()) < len(s3.splitlines())


def test_the_command_checks_its_arguments(tmp_path: Path) -> None:
    directory: Path = make_run(tmp_path / "a")
    compare_main(["--run", f"hosted={directory}", "--system", "S3", "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "latency_compare_S3.md").exists()
    with pytest.raises(SystemExit, match="LABEL=DIRECTORY"):
        compare_main(["--run", str(directory), "--out", str(tmp_path / "out")])
