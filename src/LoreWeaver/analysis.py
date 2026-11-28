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

from .error_analysis import write_error_analysis  # noqa: E402
from .metrics import _pct as percentile  # noqa: E402  (same percentile rule as summary.json)
from .pricing import (  # noqa: E402
    Price,
    find_price,
    format_usd,
    price_record,
    read_run_model,
    turn_cost,
    unpriced_text,
)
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
ABSENT: str = "--"  # a stage or count a system does not have, as opposed to a measured zero

# (stage key, row label, systems that have the stage). S1 uses a fixed prompt, so it has no
# retrieval. S1 and S2 are validated only to score them, so validation is not part of their
# pipeline. Only S3 regenerates. Commit is the scripted world actions, the same for every system.
LATENCY_STAGES: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("context", "Retrieval (context builder)", frozenset({"S2", "S3"})),
    ("generation", "Generation (first model call)", frozenset(SYSTEMS)),
    ("validate", "Validation", frozenset({"S3"})),
    ("regeneration", "Regeneration (regenerated turns only)", frozenset({"S3"})),
    ("world", "Commit (scripted world actions)", frozenset(SYSTEMS)),
    ("end_to_end", "End to end (sum of the stages above)", frozenset(SYSTEMS)),
    ("wall", "Wall clock (includes rate-limit waits)", frozenset(SYSTEMS)),
)
STAGE_SYSTEMS: dict[str, frozenset[str]] = {stage: systems for stage, _, systems in LATENCY_STAGES}
S3_SPLIT_STAGES: tuple[str, ...] = ("generation", "validate", "regeneration", "end_to_end")


def format_rate(happened: int, possible: int) -> str:
    """A rate with its counts, for example ``0.25 (3/12)``."""
    if possible == 0:
        return "n/a (0/0)"
    return f"{happened / possible:.2f} ({happened}/{possible})"


def format_milliseconds(seconds: float | None) -> str:
    """Seconds shown as milliseconds, with enough digits for sub-millisecond stages."""
    if seconds is None:
        return "n/a"
    milliseconds: float = seconds * 1000
    if milliseconds < 10:
        return f"{milliseconds:.2f}"
    if milliseconds < 100:
        return f"{milliseconds:.1f}"
    return f"{milliseconds:.0f}"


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


def mean_tokens_per_turn(rows: list[dict[str, Any]]) -> str:
    """Prompt plus completion tokens per turn, regenerations included."""
    if not rows:
        return "n/a"
    return f"{sum(sum(row['tokens']) for row in rows) / len(rows):.0f}"


def main_results_rows(observations: list[Observation], turn_rows: list[dict[str, Any]],
                      seed: int | None) -> list[list[str]]:
    """One row per metric, one column per system, for all seeds or for a single seed."""
    rows: list[list[str]] = []
    for metric, description in MAIN_METRICS:
        row: list[str] = [description]
        for system in SYSTEMS:
            happened, possible = count_outcomes(observations, metric, system, seed=seed)
            row.append(format_rate(happened, possible))
        rows.append(row)
    rows_by_system: dict[str, list[dict[str, Any]]] = {
        system: [row for row in turn_rows if row["system"] == system and (seed is None or row["seed"] == seed)]
        for system in SYSTEMS
    }
    s3_rows: list[dict[str, Any]] = rows_by_system["S3"]
    rows.append(["Turns regenerated (S3 only)", ABSENT, ABSENT,
                 format_rate(sum(row["s3_retries"] > 0 for row in s3_rows), len(s3_rows))])
    rows.append(["Turns ending in the fallback line (S3 only)", ABSENT, ABSENT,
                 format_rate(sum(bool(row["s3_fallback"]) for row in s3_rows), len(s3_rows))])
    rows.append(["Tokens per turn (mean, prompt + completion)",
                 *[mean_tokens_per_turn(rows_by_system[system]) for system in SYSTEMS]])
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


def turn_stage_seconds(row: dict[str, Any], stage: str) -> float | None:
    """Seconds one turn spent in one stage; None when the turn's log cannot tell.

    Turns logged before generation and regeneration were timed apart only have the
    total model time: it is all generation when the turn did not regenerate.
    """
    timing: dict[str, float] = row["timing"]
    regenerated: bool = row.get("s3_retries", 0) > 0
    if stage == "generation":
        if "generation" in timing:
            return timing["generation"]
        return None if regenerated else timing.get("llm")
    if stage == "regeneration":
        if "regeneration" in timing:
            return timing["regeneration"]
        return None if regenerated else 0.0
    if stage == "end_to_end":
        stages: list[str] = ["world", "llm"] + [
            name for name in ("context", "validate") if row["system"] in STAGE_SYSTEMS[name]
        ]
        return sum(timing.get(name, 0.0) for name in stages)
    return timing.get(stage)


def latency_cell(rows: list[dict[str, Any]], stage: str) -> str:
    """Median / 95th percentile of one stage over some turns, in milliseconds."""
    values: list[float] = [value for value in (turn_stage_seconds(row, stage) for row in rows)
                           if value is not None]
    if not values:
        return "n/a"
    return f"{format_milliseconds(percentile(values, 0.5))} / {format_milliseconds(percentile(values, 0.95))}"


def latency_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """One row per stage, one column per system; a stage a system does not have is ``--``."""
    rows_by_system: dict[str, list[dict[str, Any]]] = {
        system: [row for row in rows if row["system"] == system] for system in SYSTEMS
    }
    table: list[list[str]] = [["Turns", *[str(len(rows_by_system[system])) for system in SYSTEMS]]]
    for stage, label, systems in LATENCY_STAGES:
        line: list[str] = [label]
        for system in SYSTEMS:
            if system not in systems:
                line.append(ABSENT)
                continue
            stage_rows: list[dict[str, Any]] = rows_by_system[system]
            if stage == "regeneration":
                stage_rows = [row for row in stage_rows if row["s3_retries"] > 0]
            line.append(latency_cell(stage_rows, stage))
        table.append(line)
    return table


def s3_latency_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """S3 latency split by whether the turn regenerated."""
    s3_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == "S3"]
    groups: list[tuple[str, list[dict[str, Any]]]] = [
        ("S3 without regeneration", [row for row in s3_rows if row["s3_retries"] == 0]),
        ("S3 with regeneration", [row for row in s3_rows if row["s3_retries"] > 0]),
    ]
    table: list[list[str]] = []
    for name, group_rows in groups:
        line: list[str] = [name, str(len(group_rows))]
        for stage in S3_SPLIT_STAGES:
            if stage == "regeneration" and name == "S3 without regeneration":
                line.append(ABSENT)
            else:
                line.append(latency_cell(group_rows, stage))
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


COST_HEADER: list[str] = [
    "System", "Turns", "Prompt tokens per turn (mean)", "Completion tokens per turn (mean)",
    "Cost per turn, mean (USD)", "Cost per turn, p95 (USD)", "Cost per 1,000 turns (USD)",
]
FREE_TIER_NOTE: str = (
    "The runs used free-tier API keys, so their actual cost was $0. Costs are at the provider's "
    "pay-as-you-go list price. Tokens are prompt + completion per turn, S3 regenerations and "
    "schema resamples included; a generation the provider rejected after the fact reports no "
    "usage, so turns with schema failures are slightly under-counted."
)


def cost_of_rows(rows: list[dict[str, Any]], price: Price | None) -> dict[str, Any]:
    """Mean tokens and, when the model is priced, mean and p95 USD per turn for some turns."""
    prompt_tokens: list[int] = [row["tokens"][0] for row in rows]
    completion_tokens: list[int] = [row["tokens"][1] for row in rows]
    summary: dict[str, Any] = {
        "turns": len(rows),
        "mean_prompt_tokens": sum(prompt_tokens) / len(rows),
        "mean_completion_tokens": sum(completion_tokens) / len(rows),
    }
    if price is not None:
        costs: list[float] = [turn_cost(prompt, completion, price)
                              for prompt, completion in zip(prompt_tokens, completion_tokens)]
        mean_cost: float = sum(costs) / len(costs)
        summary.update(mean_cost_usd=mean_cost, p95_cost_usd=percentile(costs, 0.95),
                       cost_per_1000_turns_usd=1000 * mean_cost)
    return summary


def cost_summary(rows: list[dict[str, Any]], model: str | None, provider: str | None) -> dict[str, Any]:
    """Cost per turn for each system and for all turns, at the model's list price."""
    price: Price | None = find_price(model, provider)
    groups: list[tuple[str, list[dict[str, Any]]]] = [
        (system, [row for row in rows if row["system"] == system]) for system in SYSTEMS
    ]
    groups.append(("All", rows))
    return {
        "model": model,
        "provider": provider,
        "price": price_record(price),
        "unpriced": None if price is not None else unpriced_text(model, provider),
        "note": FREE_TIER_NOTE,
        "per_system": {name: cost_of_rows(group, price) for name, group in groups if group},
    }


def cost_rows(summary: dict[str, Any]) -> list[list[str]]:
    """One row per system (and one for all turns) of table t8_cost."""
    price: dict[str, Any] | None = summary["price"]
    marker: str = "" if price is None or price["confirmed"] else " (unconfirmed price)"
    table: list[list[str]] = []
    for name, entry in summary["per_system"].items():
        line: list[str] = [name, str(entry["turns"]), f"{entry['mean_prompt_tokens']:.0f}",
                           f"{entry['mean_completion_tokens']:.0f}"]
        if price is None:
            line += [summary["unpriced"]] * 3
        else:
            line += [format_usd(entry[key]) + marker
                     for key in ("mean_cost_usd", "p95_cost_usd", "cost_per_1000_turns_usd")]
        table.append(line)
    return table


def format_price(dollars: float) -> str:
    """A list price with two decimals, or three when it has a fraction of a cent (0.075)."""
    return f"{dollars:.2f}" if round(dollars, 2) == dollars else f"{dollars:.3f}"


def cost_note(summary: dict[str, Any]) -> str:
    """The model, price and source under table t8_cost."""
    price: dict[str, Any] | None = summary["price"]
    if price is None:
        hint: str = "" if summary["model"] else " (no run config found next to the turns; pass --model to p4-stats)"
        return f"Model: {summary['model'] or 'unknown'}{hint}. {summary['unpriced']}. {FREE_TIER_NOTE}"
    confirmed: str = "" if price["confirmed"] else " Price NOT confirmed on the official page."
    extra: str = f" ({price['note']})" if price["note"] else ""
    return (f"Model: {price['model']} on {price['provider']}. List price: "
            f"${format_price(price['input_per_million'])} input / "
            f"${format_price(price['output_per_million'])} output per million "
            f"tokens{extra}; source {price['source']}, checked {price['checked']}.{confirmed} {FREE_TIER_NOTE}")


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
    """Mean milliseconds per stage for each system, stacked; means add up to the end-to-end mean.

    A stage a system does not have adds nothing to its bar.
    """
    stages: tuple[str, ...] = ("context", "generation", "validate", "regeneration", "world")
    labels: dict[str, str] = {stage: label for stage, label, _ in LATENCY_STAGES}
    figure, axes = pyplot.subplots(figsize=(6, 4))
    bottoms: list[float] = [0.0] * len(SYSTEMS)
    for stage in stages:
        means: list[float] = []
        for system in SYSTEMS:
            values: list[float] = []
            if system in STAGE_SYSTEMS[stage]:
                values = [value for row in rows if row["system"] == system
                          if (value := turn_stage_seconds(row, stage)) is not None]
            means.append(1000 * sum(values) / len(values) if values else 0.0)
        axes.bar(list(SYSTEMS), means, bottom=bottoms, label=labels[stage].split(" (")[0])
        bottoms = [bottom + mean for bottom, mean in zip(bottoms, means)]
    axes.set_ylabel("Mean milliseconds per turn")
    axes.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0))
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


def analyze(turns_path: Path, output_directory: Path, resamples: int = 10_000,
            model: str | None = None, provider: str | None = None,
            examples_per_category: int = 3) -> dict[str, Any]:
    """Write all tables, figures, ``error_analysis.md`` and ``stats.json``; returns the numbers
    written to stats.json.

    ``model`` prices the cost table; without it the model (and provider) come from the run's
    config next to ``turns_path`` (see ``pricing.read_run_model``).
    """
    rows: list[dict[str, Any]] = read_rows(turns_path)
    if not rows:
        raise ValueError(f"no turns found in {turns_path}")
    for row in rows:
        row.setdefault("seed", 0)  # rows logged before seeds were recorded are seed 0
    if model is None:
        model, provider = read_run_model(turns_path)
    tables_directory: Path = output_directory / "tables"
    figures_directory: Path = output_directory / "figures"
    tables_directory.mkdir(parents=True, exist_ok=True)
    figures_directory.mkdir(parents=True, exist_ok=True)

    observations: list[Observation] = extract_observations(rows)
    seeds: list[int] = sorted({row["seed"] for row in rows})
    results: list[ComparisonResult] = compare_all(observations, resamples=resamples)

    system_header: list[str] = ["Metric", *SYSTEMS]
    write_table(tables_directory, "t1_main_results", system_header,
                main_results_rows(observations, rows, None))
    write_table(tables_directory, "t2_paired_differences", COMPARISON_HEADER, comparison_rows(results))
    write_table(tables_directory, "t3_leak_by_level", ["Level", *SYSTEMS], leak_level_rows(observations))
    write_table(tables_directory, "t4_latency",
                ["Stage", *[f"{system} median / p95 (ms)" for system in SYSTEMS]], latency_rows(rows))
    s3_labels: dict[str, str] = {stage: label.split(" (")[0] for stage, label, _ in LATENCY_STAGES}
    write_table(tables_directory, "t4b_latency_s3_regeneration",
                ["Group", "Turns", *[f"{s3_labels[stage]} median / p95 (ms)" for stage in S3_SPLIT_STAGES]],
                s3_latency_rows(rows))
    write_table(tables_directory, "t5_s3_behaviour", ["Count", "Value"], s3_behaviour_rows(rows))
    for seed in seeds:
        write_table(tables_directory, f"t6_results_seed{seed}", system_header,
                    main_results_rows(observations, rows, seed))
    agreement: list[list[str]] = agreement_rows(observations, seeds)
    if agreement:
        write_table(tables_directory, "t7_seed_agreement", ["Metric", *SYSTEMS], agreement)
    cost: dict[str, Any] = cost_summary(rows, model, provider)
    write_table(tables_directory, "t8_cost", COST_HEADER, cost_rows(cost))
    cost_markdown: Path = tables_directory / "t8_cost.md"
    cost_markdown.write_text(cost_markdown.read_text() + "\n" + cost_note(cost) + "\n")
    errors: dict[str, Any] = write_error_analysis(rows, output_directory, str(turns_path),
                                                  examples_per_category)

    draw_forest_plot(results, figures_directory / "f1_paired_differences.png")
    draw_latency_plot(rows, figures_directory / "f2_latency.png")
    draw_episode_plot(observations, figures_directory / "f3_per_episode.png")

    statistics: dict[str, Any] = {
        "turns_analyzed": len(rows),
        "seeds": seeds,
        "episodes": sorted({row["episode"] for row in rows}),
        "resamples": resamples,
        "comparisons": [asdict(result) for result in results],
        "cost": cost,
        "error_analysis": errors,
    }
    (output_directory / "stats.json").write_text(json.dumps(statistics, indent=2))
    return statistics
