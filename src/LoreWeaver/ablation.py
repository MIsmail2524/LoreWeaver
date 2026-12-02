"""Memory ablation (P8): the same episodes with graph-only, summary and embedding memory.

Each mode is a separate run directory made with ``loreweaver run --memory <mode>``. Rows are
relabelled with their mode, so the existing paired tests (exact McNemar, Holm over the family)
compare one mode with the graph-only baseline on the same seed, episode and turn.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .metrics import summarize
from .runplan import read_rows
from .stats import Observation, extract_observations, holm_adjust, mcnemar_exact_p_value, paired_outcome_counts

BASELINE: str = "graph"
METRICS: tuple[tuple[str, str, str], ...] = (
    ("contradiction", "contradiction_rate", "contradicting turns"),
    ("leak", "leak_rate", "secrets leaked"),
    ("consequence", "consequence_propagation", "consequences stated"),
    ("illegal_turn", "turns_with_illegal_action", "turns with an illegal action"),
)


def load_mode(run_directory: str | Path, system: str) -> tuple[str, list[dict[str, Any]]]:
    """The memory mode a run used (from its manifest) and its rows for one system."""
    directory: Path = Path(run_directory)
    manifest: dict[str, Any] = json.loads((directory / "config.json").read_text())
    mode: str = manifest.get("memory", BASELINE)
    return mode, [row for row in read_rows(directory / "turns.jsonl") if row["system"] == system]


def relabel(rows: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    return [{**row, "system": mode} for row in rows]


def tokens_per_turn(rows: list[dict[str, Any]]) -> float:
    return sum(sum(row["tokens"]) for row in rows) / len(rows) if rows else 0.0


def memory_activity(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Summary updates, rejected summaries and retrieved events, from the last row of each unit."""
    last_of_unit: dict[tuple, dict[str, Any]] = {}
    retrieved: int = 0
    for row in rows:
        info: dict[str, Any] | None = row.get("memory")
        if info:
            last_of_unit[(row["seed"], row["episode"])] = info
            retrieved += len(info.get("retrieved", []))
    return {"summary_updates": sum(info["summary_updates"] for info in last_of_unit.values()),
            "drift_rejections": sum(info["drift_rejections"] for info in last_of_unit.values()),
            "events_retrieved": retrieved}


def compare_modes(rows_by_mode: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    if BASELINE not in rows_by_mode:
        raise ValueError(f"the comparison needs a {BASELINE} run as the baseline")
    summaries: dict[str, dict[str, Any]] = {mode: summarize(rows) for mode, rows in rows_by_mode.items()}
    observations: list[Observation] = extract_observations(
        [row for mode, rows in rows_by_mode.items() for row in relabel(rows, mode)])
    comparisons: list[dict[str, Any]] = []
    for mode in rows_by_mode:
        if mode == BASELINE:
            continue
        for metric, _, label in METRICS:
            only_mode, only_baseline = paired_outcome_counts(observations, metric, mode, BASELINE)
            comparisons.append({"mode": mode, "metric": metric, "label": label, "only_mode": only_mode,
                                "only_baseline": only_baseline,
                                "p_value": mcnemar_exact_p_value(only_mode, only_baseline)})
    adjusted: list[float] = holm_adjust([item["p_value"] for item in comparisons])
    for item, value in zip(comparisons, adjusted):
        item["p_value_holm"] = value
    return {
        "modes": list(rows_by_mode),
        "summaries": {mode: {key: summary[key] for _, key, _ in METRICS} for mode, summary in summaries.items()},
        "tokens_per_turn": {mode: tokens_per_turn(rows) for mode, rows in rows_by_mode.items()},
        "memory_activity": {mode: memory_activity(rows) for mode, rows in rows_by_mode.items()},
        "comparisons": comparisons,
    }


def format_report(result: dict[str, Any], system: str) -> str:
    modes: list[str] = result["modes"]
    lines: list[str] = [f"Memory ablation on {system}. Baseline: {BASELINE}.", "",
                        "| metric | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for _, key, label in METRICS:
        cells: list[str] = []
        for mode in modes:
            cell: dict[str, Any] = result["summaries"][mode][key]
            cells.append(f"{cell['k']}/{cell['n']}")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("| tokens per turn | " + " | ".join(f"{result['tokens_per_turn'][mode]:.0f}" for mode in modes) + " |")
    lines += ["", "Paired against the baseline on the same turns (exact McNemar, Holm over all rows):", "",
              "| mode | metric | only mode | only baseline | p | p (Holm) |", "|---|---|---|---|---|---|"]
    for item in result["comparisons"]:
        lines.append(f"| {item['mode']} | {item['label']} | {item['only_mode']} | {item['only_baseline']} "
                     f"| {item['p_value']:.3f} | {item['p_value_holm']:.3f} |")
    lines += ["", "Memory activity: " + "; ".join(
        f"{mode}: {activity['summary_updates']} summaries kept, {activity['drift_rejections']} rejected as drift, "
        f"{activity['events_retrieved']} events retrieved" for mode, activity in result["memory_activity"].items()
        if mode != BASELINE)]
    return "\n".join(lines)
