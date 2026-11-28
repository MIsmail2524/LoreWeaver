"""Tests for the run manifest: checksums, provenance and resume compatibility."""
from __future__ import annotations

import json
from pathlib import Path

from LoreWeaver.manifest import (
    COMPARED_KEYS,
    file_checksum,
    incompatibilities,
    library_versions,
    package_checksums,
    provenance,
    write_json,
)

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: str = str(ROOT / "world" / "a3_world.yaml")
EPISODES: str = str(ROOT / "episodes" / "a3_episodes.yaml")


def test_file_checksum_changes_with_content(tmp_path: Path) -> None:
    file_path: Path = tmp_path / "example.txt"
    file_path.write_text("first")
    first_checksum: str = file_checksum(file_path)
    file_path.write_text("second")
    assert file_checksum(file_path) != first_checksum
    assert len(first_checksum) == 64


def test_package_checksums_cover_the_main_modules() -> None:
    checksums: dict[str, str] = package_checksums()
    for module_name in ("prompts.py", "validator.py", "metrics.py", "harness.py"):
        assert module_name in checksums


def test_library_versions_report_missing_libraries() -> None:
    versions: dict[str, str] = library_versions()
    assert versions["pydantic"] != "not installed"
    assert set(versions) >= {"networkx", "numpy", "scipy"}


def test_provenance_has_every_compared_checksum() -> None:
    facts: dict = provenance(WORLD, EPISODES)
    assert len(facts["world_checksum"]) == 64
    assert len(facts["episodes_checksum"]) == 64
    assert isinstance(facts["git_has_uncommitted_changes"], bool)
    assert "prompts.py" in facts["code_checksums"]


def test_identical_manifests_are_compatible() -> None:
    manifest: dict = {key: f"value of {key}" for key in COMPARED_KEYS}
    assert incompatibilities(manifest, dict(manifest)) == []


def test_changed_model_and_changed_code_are_reported() -> None:
    stored: dict = {key: "same" for key in COMPARED_KEYS}
    stored["code_checksums"] = {"prompts.py": "aaa", "validator.py": "bbb"}
    now: dict = dict(stored)
    now["model"] = "other-model"
    now["code_checksums"] = {"prompts.py": "changed", "validator.py": "bbb"}
    problems: list[str] = incompatibilities(stored, now)
    assert len(problems) == 2
    assert any("model" in problem and "other-model" in problem for problem in problems)
    assert any("prompts.py" in problem and "validator.py" not in problem for problem in problems)


def test_write_json_round_trips(tmp_path: Path) -> None:
    path: Path = tmp_path / "manifest.json"
    write_json(path, {"status": "running", "seeds": [0, 1]})
    assert json.loads(path.read_text()) == {"status": "running", "seeds": [0, 1]}
