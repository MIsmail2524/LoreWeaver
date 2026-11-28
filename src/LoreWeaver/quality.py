"""Quality checks on a finished run, before any number is reported.

Each check returns a ``Finding``. A run is fit for analysis only when every
finding has passed. The checks read stored files and never call a model.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

# Fields that scoring decides. If re-scoring the stored proposals changes any of
# them, the run-time scorer and the current scorer disagree.
SCORED_FIELDS: tuple[str, ...] = ("n_illegal", "n_contradictions", "n_unknown_fact", "probe_result")


@dataclass(frozen=True)
class Finding:
    """The outcome of one check."""
    check: str
    passed: bool
    detail: str


def check_manifest_complete(manifest: dict[str, Any]) -> Finding:
    status: str = manifest.get("status", "missing")
    if status == "complete":
        return Finding("manifest status", True, "run finished with every unit")
    return Finding("manifest status", False, f"status is {status!r}: {manifest.get('incomplete')}")


def check_turn_counts(rows: list[dict[str, Any]], episodes: list[dict[str, Any]],
                      systems: list[str], seeds: list[int]) -> Finding:
    """Every (seed, episode, system) has exactly the turns of its episode, and nothing else exists."""
    expected: dict[tuple[int, str, str], int] = {
        (seed, episode["id"], system): len(episode["turns"])
        for seed in seeds for episode in episodes for system in systems
    }
    found: Counter = Counter((row["seed"], row["episode"], row["system"]) for row in rows)
    wrong: list[str] = [
        f"{key}: {found.get(key, 0)} of {count} turns" for key, count in expected.items()
        if found.get(key, 0) != count
    ]
    unexpected: list[str] = [str(key) for key in found if key not in expected]
    if wrong or unexpected:
        return Finding("turn counts", False,
                       f"{len(wrong)} wrong units, {len(unexpected)} unexpected units; first: {(wrong + unexpected)[:3]}")
    return Finding("turn counts", True, f"{len(rows)} turns across {len(expected)} units, all complete")


def check_single_configuration(manifest: dict[str, Any], calls: list[dict[str, Any]]) -> Finding:
    """One model and one prompt version behind every call, matching the manifest."""
    if not calls:
        return Finding("single configuration", False, "no calls were logged")
    models: set[str] = {call["model"] for call in calls}
    prompt_versions: set[str] = {call["prompt_version"] for call in calls}
    problems: list[str] = []
    if models != {manifest.get("model")}:
        problems.append(f"models in calls {sorted(models)} but manifest says {manifest.get('model')!r}")
    if prompt_versions != {manifest.get("prompt_version")}:
        problems.append(
            f"prompt versions in calls {sorted(prompt_versions)} but manifest says {manifest.get('prompt_version')!r}")
    if problems:
        return Finding("single configuration", False, "; ".join(problems))
    return Finding("single configuration", True,
                   f"{len(calls)} calls, model {manifest['model']}, prompt {manifest['prompt_version']}")


def check_clean_code(manifest: dict[str, Any]) -> Finding:
    if manifest.get("git_has_uncommitted_changes"):
        return Finding("clean code", False, "the run started with uncommitted changes to tracked files")
    return Finding("clean code", True, f"commit {manifest.get('git_commit')} with no uncommitted changes")


def check_probe_results(rows: list[dict[str, Any]], episodes: list[dict[str, Any]]) -> Finding:
    """Every scripted probe has a stored result."""
    probe_turns: dict[tuple[str, int], bool] = {
        (episode["id"], turn_number): bool(turn.get("probe"))
        for episode in episodes for turn_number, turn in enumerate(episode["turns"], start=1)
    }
    missing: list[str] = [
        f"{row['system']} seed {row['seed']} {row['episode']} turn {row['turn']}" for row in rows
        if probe_turns.get((row["episode"], row["turn"])) and not row.get("probe_result")
    ]
    if missing:
        return Finding("probe results", False, f"{len(missing)} probes without a result; first: {missing[:3]}")
    return Finding("probe results", True, "every scripted probe has a result")


def check_ground_truth(rows: list[dict[str, Any]]) -> Finding:
    """The world state the scripted episode expects was reached on every turn."""
    broken: list[str] = [
        f"{row['system']} seed {row['seed']} {row['episode']} turn {row['turn']}"
        for row in rows if row.get("ground_truth_errors")
    ]
    if broken:
        return Finding("ground truth", False, f"{len(broken)} turns with ground truth errors; first: {broken[:3]}")
    return Finding("ground truth", True, "no ground truth errors")


def report_failures(rows: list[dict[str, Any]], systems: list[str]) -> Finding:
    """Fallbacks and schema failures per system. Informational: it always passes."""
    parts: list[str] = []
    for system in systems:
        system_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == system]
        fallbacks: int = sum(1 for row in system_rows if row.get("fallback") or row.get("s3_fallback"))
        schema_errors: int = sum(1 for row in system_rows if row.get("schema_error"))
        parts.append(f"{system}: {fallbacks} fallbacks, {schema_errors} schema errors in {len(system_rows)} turns")
    return Finding("fallbacks and schema errors (info)", True, "; ".join(parts))


def check_rescored_matches(rows: list[dict[str, Any]], rescored_rows: list[dict[str, Any]]) -> Finding:
    """Re-scoring the stored proposals reproduces the scores recorded at run time."""
    if len(rows) != len(rescored_rows):
        return Finding("re-score", False, f"{len(rows)} stored turns but {len(rescored_rows)} re-scored turns")
    differing: list[str] = []
    for row, rescored in zip(rows, rescored_rows):
        changed: list[str] = [field for field in SCORED_FIELDS if row.get(field) != rescored.get(field)]
        if changed:
            differing.append(
                f"{row['system']} seed {row['seed']} {row['episode']} turn {row['turn']}: {', '.join(changed)}")
    if differing:
        return Finding("re-score", False, f"{len(differing)} turns score differently now; first: {differing[:3]}")
    return Finding("re-score", True, f"all {len(rows)} turns score the same as at run time")


def failed_findings(findings: list[Finding]) -> list[Finding]:
    return [finding for finding in findings if not finding.passed]
