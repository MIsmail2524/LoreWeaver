"""Freeze the final results: a checksum manifest that later edits cannot change quietly."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

FREEZE_FILE: str = "freeze.json"
INPUT_FILES: list[str] = ["world/a4_world.yaml", "episodes/a4_final_episodes.yaml"]


def file_checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_output(arguments: list[str], directory: Path) -> str:
    try:
        completed = subprocess.run(["git", *arguments], cwd=directory, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return ""
    return completed.stdout.strip()


def collect_files(run_directory: Path, repository: Path) -> dict[str, str]:
    """Checksums of every result file of the run plus the frozen input files."""
    files: dict[str, str] = {}
    for path in sorted(run_directory.rglob("*")):
        if path.is_file() and path.name != FREEZE_FILE:
            files[str(path.relative_to(run_directory))] = file_checksum(path)
    for name in INPUT_FILES:
        if (repository / name).exists():
            files[f"inputs/{name}"] = file_checksum(repository / name)
    return files


def build_freeze(run_directory: Path, repository: Path) -> dict:
    return {
        "commit": git_output(["rev-parse", "HEAD"], repository),
        "dirty": bool(git_output(["status", "--porcelain"], repository)),
        "files": collect_files(run_directory, repository),
    }


def write_freeze(run_directory: Path, repository: Path) -> dict:
    freeze: dict = build_freeze(run_directory, repository)
    (run_directory / FREEZE_FILE).write_text(json.dumps(freeze, indent=2, sort_keys=True))
    return freeze


def check_freeze(run_directory: Path, repository: Path) -> list[str]:
    """Differences from the stored manifest; empty means the results are unchanged."""
    stored: dict[str, str] = json.loads((run_directory / FREEZE_FILE).read_text())["files"]
    current: dict[str, str] = collect_files(run_directory, repository)
    problems: list[str] = [f"missing: {name}" for name in sorted(stored.keys() - current.keys())]
    problems += [f"new: {name}" for name in sorted(current.keys() - stored.keys())]
    problems += [f"changed: {name}" for name in sorted(stored.keys() & current.keys()) if stored[name] != current[name]]
    return problems
