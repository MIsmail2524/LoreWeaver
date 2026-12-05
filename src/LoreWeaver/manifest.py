"""Run manifest: the record of exactly what produced a run's results.

A run writes its manifest when it starts and updates it when it ends. On resume,
the new settings are compared with the stored ones so that two halves of one
run can never come from different code, prompts, worlds or models.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import subprocess
from pathlib import Path
from typing import Any

PACKAGE_DIRECTORY: Path = Path(__file__).resolve().parent

TRACKED_LIBRARIES: tuple[str, ...] = (
    "networkx", "pydantic", "PyYAML", "groq", "openai", "numpy", "scipy", "statsmodels", "matplotlib",
)

# A resumed run must agree with the stored manifest on all of these.
COMPARED_KEYS: tuple[str, ...] = (
    "provider", "model", "temperature", "reasoning_effort", "prompt_version", "regen_version",
    "s3_max_retries", "history_format", "player_lines", "world_checksum",
    "episodes_checksum", "code_checksums", "systems", "seeds", "episodes", "memory",
    "context_radius", "scope_entities",
)
DEFAULTS: dict[str, Any] = {"memory": "graph", "context_radius": 2, "scope_entities": False}  # for manifests written before the setting existed


def file_checksum(path: Path) -> str:
    """SHA-256 of a file's bytes, as hexadecimal text."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package_checksums() -> dict[str, str]:
    """Checksum of every Python file in the LoreWeaver package, by file name."""
    return {path.name: file_checksum(path) for path in sorted(PACKAGE_DIRECTORY.glob("*.py"))}


def library_versions() -> dict[str, str]:
    """Installed version of each library the results depend on."""
    versions: dict[str, str] = {}
    for library in TRACKED_LIBRARIES:
        try:
            versions[library] = importlib.metadata.version(library)
        except importlib.metadata.PackageNotFoundError:
            versions[library] = "not installed"
    return versions


def git_output(arguments: list[str]) -> str | None:
    """Output of a git command, or None when git or the repository is missing."""
    try:
        return subprocess.check_output(
            ["git", *arguments], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def provenance(world_path: str, episodes_path: str) -> dict[str, Any]:
    """Facts about the code, data and environment behind a run."""
    uncommitted: str | None = git_output(["status", "--porcelain", "--untracked-files=no"])
    return {
        "git_commit": git_output(["rev-parse", "--short", "HEAD"]) or "unknown",
        "git_has_uncommitted_changes": bool(uncommitted),
        "world_checksum": file_checksum(Path(world_path)),
        "episodes_checksum": file_checksum(Path(episodes_path)),
        "code_checksums": package_checksums(),
        "library_versions": library_versions(),
    }


def incompatibilities(previous: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """Settings that differ between a stored manifest and the one a resume would write."""
    problems: list[str] = []
    for key in COMPARED_KEYS:
        stored: Any = previous.get(key, DEFAULTS.get(key))
        now: Any = current.get(key, DEFAULTS.get(key))
        if stored == now:
            continue
        if isinstance(stored, dict) and isinstance(now, dict):
            names: set[str] = set(stored) | set(now)
            changed: list[str] = sorted(name for name in names if stored.get(name) != now.get(name))
            problems.append(f"{key}: changed {', '.join(changed)}")
        else:
            problems.append(f"{key}: stored {stored!r}, now {now!r}")
    return problems


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Write a dictionary as indented JSON."""
    path.write_text(json.dumps(data, indent=2))
