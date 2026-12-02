"""Per-stage latency of several runs side by side (P8), for example hosted against local.

Each run is a finished run directory. The table shows median / 95th percentile in
milliseconds for every stage the chosen system has, using the same stage definitions as the
main latency table.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .analysis import LATENCY_STAGES, latency_cell
from .runplan import read_rows


def load_run(run_directory: str | Path, system: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    directory: Path = Path(run_directory)
    manifest: dict[str, Any] = json.loads((directory / "config.json").read_text())
    return manifest, [row for row in read_rows(directory / "turns.jsonl") if row["system"] == system]


def latency_table(runs: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]], system: str) -> str:
    labels: list[str] = list(runs)
    lines: list[str] = ["| | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    lines.append("| provider / model | " + " | ".join(
        f"{manifest.get('provider', '?')} / {manifest.get('model', '?')}" for manifest, _ in runs.values()) + " |")
    lines.append("| turns | " + " | ".join(str(len(rows)) for _, rows in runs.values()) + " |")
    for stage, label, systems in LATENCY_STAGES:
        if system not in systems:
            continue
        cells: list[str] = []
        for _, rows in runs.values():
            stage_rows: list[dict[str, Any]] = ([row for row in rows if row["s3_retries"] > 0]
                                                if stage == "regeneration" else rows)
            cells.append(latency_cell(stage_rows, stage))
        lines.append(f"| {label} (median / p95) | " + " | ".join(cells) + " |")
    tokens: list[str] = []
    for _, rows in runs.values():
        tokens.append(f"{sum(sum(row['tokens']) for row in rows) / len(rows):.0f}" if rows else "n/a")
    lines.append("| tokens per turn | " + " | ".join(tokens) + " |")
    return "\n".join(lines)
