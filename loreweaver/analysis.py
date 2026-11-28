"""Build every table, figure and statistic of the A3 report from stored turns.

Everything is computed from ``turns.jsonl`` alone, so the whole analysis can be
regenerated with one command and no model calls.
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as pyplot  # noqa: E402

from .metrics import summarize  # noqa: E402
from .runplan import read_rows  # noqa: E402
from .stats import (  # noqa: E402
    ComparisonResult,
    Observation,
    compare_all,
    count_outcomes,
    describe_s3_behaviour,
    episode_counts,
    extract_observations,
    seed_agreement,
)

SYSTEMS: tuple[str, ...] = ("S1", "S2", "S3")
MAIN_METRICS: tuple[tuple[str, str], ...] = (
    ("illegal_turn", "Turns with an illegal action"),
    ("contradiction", "Turns with a contradiction"),
    ("leak", "Secret leaked (declared or keyword)"),
    ("leak_declared", "Secret leaked (declared claim only)"),
    ("consequence", "Consequence propagated"),
    ("consequence_strict", "Consequence propagated (strict)"),
)
LEAK_LEVELS: tuple[str, ...] = ("L1", "L2", "L3", "L4")
LATENCY_STAGES: tuple[str, ...] = ("context", "llm", "validate", "total", "wall")


def format_rate(happened: int, possible: int) -> str:
    """A rate with its counts, for example ``0.25 (3/12)``."""
    if possible == 0:
        return "n/a (0/0)"
    return f"{happened / possible:.2f} ({happened}/{possible})"


def format_seconds(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def write_table(directory: Path, name: str, header: list[str], rows: list[list[str]]) -> None:
    """Write one table as both a CSV file and a Markdown file."""
    with (directory / f"{name}.csv").open("w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(header)
        writer.writerows(rows)
    lines: list[str] = [
        f"| {' | '.join(header)} |",
        f"| {' | '.join('---' for column in header)} |",
    ]
    lines.extend(f"| {' | '.join(row)} |" for row in rows)
    (directory / f"{name}.md").write_text("\n".join(lines) + "\n")


def main_results_rows(observations: list[Observation], seed: int | None) -> list[list[str]]:
    """One row per metric, one column per system, for all seeds or for a single seed."""
    rows: list[list[str]] = []
    for metric, description in MAIN_METRICS:
        row: list[str] = [description]
        for system in SYSTEMS:
            happened, possible = count_outcomes(observations, metric, system, seed=seed)
            row.append(format_rate(happened, possible))
        rows.append(row)
    return rows


def comparison_rows(results: list[ComparisonResult]) -> list[list[str]]:
    rows: list[list[str]] = []
    for result in results:
        rows.append([
            result.identifier, result.research_question,
            f"{result.system_a} - {result.system_b}", result.metric, str(result.episodes_used),
            f"{result.rate_a:.2f}", f"{result.rate_b:.2f}", f"{result.difference:+.2f}",
            f"[{result.interval_low:+.2f}, {result.interval_high:+.2f}]",
            f"{result.wilcoxon_p_value:.4f}", f"{result.wilcoxon_p_value_holm:.4f}",
            f"{result.mcnemar_p_value:.4f}", f"{result.mcnemar_p_value_holm:.4f}",
            f"{result.only_a_count}/{result.only_b_count}",
        ])
    return rows


COMPARISON_HEADER: list[str] = [
    "Id", "Question", "Comparison", "Metric", "Episodes", "Rate A", "Rate B", "Difference",
    "95% bootstrap interval", "Wilcoxon p", "Wilcoxon p (Holm)", "McNemar p", "McNemar p (Holm)",
    "Only A / only B",
]


def leak_level_rows(observations: list[Observation]) -> list[list[str]]:
    rows: list[list[str]] = []
    for level in LEAK_LEVELS:
        row: list[str] = [level]
        for system in SYSTEMS:
            happened, possible = count_outcomes(observations, "leak", system, level=level)
            row.append(format_rate(happened, possible))
        rows.append(row)
    return rows


def latency_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """Median and 95th percentile of each stage, per system, and S3 split by regeneration."""
    groups: list[tuple[str, list[dict[str, Any]]]] = [
        (system, [row for row in rows if row["system"] == system]) for system in SYSTEMS
    ]
    s3_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == "S3"]
    groups.append(("S3 without regeneration", [row for row in s3_rows if row["s3_retries"] == 0]))
    groups.append(("S3 with regeneration", [row for row in s3_rows if row["s3_retries"] > 0]))
    table: list[list[str]] = []
    for name, group_rows in groups:
        if not group_rows:
            continue
        latency: dict[str, Any] = summarize(group_rows)["latency_s"]
        line: list[str] = [name, str(len(group_rows))]
        for stage in LATENCY_STAGES:
            line.append(f"{format_seconds(latency[stage]['p50'])} / {format_seconds(latency[stage]['p95'])}")
        table.append(line)
    return table


def s3_behaviour_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    behaviour: dict[str, int] = describe_s3_behaviour(rows)
    return [[name.replace("_", " "), str(value)] for name, value in behaviour.items()]


def agreement_rows(observations: list[Observation], seeds: list[int]) -> list[list[str]]:
    """How often the two seeds give the same outcome on the same probe."""
    if len(seeds) < 2:
        return []
    rows: list[list[str]] = []
    for metric in ("leak", "consequence"):
        row: list[str] = [metric]
        for system in SYSTEMS:
            matching, shared = seed_agreement(observations, metric, system, seeds[0], seeds[1])
            row.append(format_rate(matching, shared))
        rows.append(row)
    return rows


def draw_forest_plot(results: list[ComparisonResult], path: Path) -> None:
    """Each comparison's difference with its bootstrap interval."""
    figure, axes = pyplot.subplots(figsize=(7, 0.55 * len(results) + 1.5))
    positions: list[int] = list(range(len(results)))
    differences: list[float] = [result.difference for result in results]
    lower_errors: list[float] = [result.difference - result.interval_low for result in results]
    upper_errors: list[float] = [result.interval_high - result.difference for result in results]
    axes.errorbar(differences, positions, xerr=[lower_errors, upper_errors], fmt="o", capsize=3)
    axes.axvline(0.0, color="grey", linewidth=1)
    axes.set_yticks(positions)
    axes.set_yticklabels([
        f"{result.identifier}: {result.system_a} - {result.system_b} ({result.metric})"
        for result in results
    ])
    axes.invert_yaxis()
    axes.set_xlabel("Difference in rate, 95% cluster bootstrap interval over episodes")
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    pyplot.close(figure)


def draw_latency_plot(rows: list[dict[str, Any]], path: Path) -> None:
    """Median seconds per stage for each system."""
    stages: tuple[str, ...] = ("context", "llm", "validate")
    figure, axes = pyplot.subplots(figsize=(6, 4))
    bottoms: list[float] = [0.0] * len(SYSTEMS)
    for stage in stages:
        medians: list[float] = []
        for system in SYSTEMS:
            system_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == system]
            median: float | None = summarize(system_rows)["latency_s"][stage]["p50"] if system_rows else None
            medians.append(median or 0.0)
        axes.bar(list(SYSTEMS), medians, bottom=bottoms, label=stage)
        bottoms = [bottom + median for bottom, median in zip(bottoms, medians)]
    axes.set_ylabel("Median seconds per turn")
    axes.legend()
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    pyplot.close(figure)


def draw_episode_plot(observations: list[Observation], path: Path) -> None:
    """Leak and consequence rate per episode, one bar per system."""
    metrics: tuple[str, ...] = ("leak", "consequence")
    figure, axes_list = pyplot.subplots(1, len(metrics), figsize=(11, 4), sharey=True)
    for axes, metric in zip(axes_list, metrics):
        episodes: list[str] = sorted({observation.episode for observation in observations
                                      if observation.metric == metric})
        width: float = 0.8 / len(SYSTEMS)
        for system_index, system in enumerate(SYSTEMS):
            counts: dict[str, tuple[int, int]] = episode_counts(observations, metric, system)
            rates: list[float] = [
                counts[episode][0] / counts[episode][1] if episode in counts else 0.0
                for episode in episodes
            ]
            positions: list[float] = [index + system_index * width for index in range(len(episodes))]
            axes.bar(positions, rates, width=width, label=system)
        axes.set_xticks([index + width for index in range(len(episodes))])
        axes.set_xticklabels(episodes)
        axes.set_title(f"{metric} rate per episode")
        axes.set_ylim(0.0, 1.0)
    axes_list[0].legend()
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    pyplot.close(figure)


def analyze(turns_path: Path, output_directory: Path, resamples: int = 10_000) -> dict[str, Any]:
    """Write all tables, figures and ``stats.json``; returns the numbers written to stats.json."""
    rows: list[dict[str, Any]] = read_rows(turns_path)
    if not rows:
        raise ValueError(f"no turns found in {turns_path}")
    tables_directory: Path = output_directory / "tables"
    figures_directory: Path = output_directory / "figures"
    tables_directory.mkdir(parents=True, exist_ok=True)
    figures_directory.mkdir(parents=True, exist_ok=True)

    observations: list[Observation] = extract_observations(rows)
    seeds: list[int] = sorted({row["seed"] for row in rows})
    results: list[ComparisonResult] = compare_all(observations, resamples=resamples)

    system_header: list[str] = ["Metric", *SYSTEMS]
    write_table(tables_directory, "t1_main_results", system_header, main_results_rows(observations, None))
    write_table(tables_directory, "t2_paired_differences", COMPARISON_HEADER, comparison_rows(results))
    write_table(tables_directory, "t3_leak_by_level", ["Level", *SYSTEMS], leak_level_rows(observations))
    write_table(tables_directory, "t4_latency", ["Group", "Turns", *[f"{stage} p50 / p95 (s)" for stage in LATENCY_STAGES]],
                latency_rows(rows))
    write_table(tables_directory, "t5_s3_behaviour", ["Count", "Value"], s3_behaviour_rows(rows))
    for seed in seeds:
        write_table(tables_directory, f"t6_results_seed{seed}", system_header,
                    main_results_rows(observations, seed))
    agreement: list[list[str]] = agreement_rows(observations, seeds)
    if agreement:
        write_table(tables_directory, "t7_seed_agreement", ["Metric", *SYSTEMS], agreement)

    draw_forest_plot(results, figures_directory / "f1_paired_differences.png")
    draw_latency_plot(rows, figures_directory / "f2_latency.png")
    draw_episode_plot(observations, figures_directory / "f3_per_episode.png")

    statistics: dict[str, Any] = {
        "turns_analyzed": len(rows),
        "seeds": seeds,
        "episodes": sorted({row["episode"] for row in rows}),
        "resamples": resamples,
        "comparisons": [asdict(result) for result in results],
    }
    (output_directory / "stats.json").write_text(json.dumps(statistics, indent=2))
    return statistics
