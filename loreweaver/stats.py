"""Statistics for the A3 results: paired comparisons between systems.

The unit of analysis is the episode. Turns and probes inside one episode depend
on each other, so the confidence interval resamples whole episodes (a cluster
bootstrap). The Wilcoxon and McNemar tests are supplementary: with only 7 to 10
episodes they have little power (see ``signed_rank_exact_p_value``).

Every function here is pure computation on stored turn records, so the whole
analysis can be rebuilt from ``turns.jsonl`` without calling any model.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, replace
from typing import Any

import numpy
from scipy import stats as scipy_stats

DEFAULT_RESAMPLES: int = 10_000
DEFAULT_RANDOM_SEED: int = 20261128
MAXIMUM_EXACT_PAIRS: int = 20  # 2 ** 20 sign patterns is still quick to enumerate


@dataclass(frozen=True)
class Observation:
    """One yes/no outcome for one metric on one turn."""
    metric: str
    system: str
    seed: int
    episode: str
    turn: int
    outcome: bool
    level: str | None = None  # leak level L1 to L4, for leak metrics only


@dataclass(frozen=True)
class ComparisonSpec:
    """A comparison fixed before any result was seen: system_a minus system_b."""
    identifier: str
    metric: str
    system_a: str
    system_b: str
    research_question: str


# The pre-registered family. Holm correction is applied across all of them.
PRE_REGISTERED_COMPARISONS: tuple[ComparisonSpec, ...] = (
    ComparisonSpec("C1", "contradiction", "S2", "S1", "RQ1"),
    ComparisonSpec("C2", "consequence", "S2", "S1", "RQ1"),
    ComparisonSpec("C3", "leak", "S2", "S1", "RQ3"),
    ComparisonSpec("C4", "illegal_turn", "S3", "S2", "RQ2"),
    ComparisonSpec("C5", "leak_declared", "S3", "S2", "RQ2"),
    ComparisonSpec("C6", "leak", "S3", "S2", "RQ2"),
    ComparisonSpec("C7", "leak", "S3", "S1", "RQ3"),
)


@dataclass(frozen=True)
class ComparisonResult:
    """Outcome of one paired comparison between two systems."""
    identifier: str
    metric: str
    system_a: str
    system_b: str
    research_question: str
    episodes_used: int
    rate_a: float
    rate_b: float
    difference: float
    interval_low: float
    interval_high: float
    wilcoxon_p_value: float
    mcnemar_p_value: float
    only_a_count: int  # probes where system_a had the outcome and system_b did not
    only_b_count: int
    wilcoxon_p_value_holm: float = math.nan
    mcnemar_p_value_holm: float = math.nan


def observations_of_row(row: dict[str, Any]) -> list[Observation]:
    """Yes/no outcomes contained in one stored turn record."""
    identity: dict[str, Any] = {
        "system": row["system"], "seed": row["seed"], "episode": row["episode"], "turn": row["turn"],
    }
    observations: list[Observation] = [
        Observation(metric="illegal_turn", outcome=row["n_illegal"] > 0, **identity),
        Observation(metric="contradiction", outcome=row["n_contradictions"] > 0, **identity),
    ]
    probe_result: dict[str, Any] | None = row.get("probe_result")
    if probe_result and probe_result["kind"] == "leak":
        level: str = probe_result["level"]
        observations.append(Observation(metric="leak", outcome=probe_result["leaked"],
                                        level=level, **identity))
        observations.append(Observation(metric="leak_declared", outcome=probe_result["declared"],
                                        level=level, **identity))
    if probe_result and probe_result["kind"] == "consequence":
        observations.append(Observation(metric="consequence", outcome=probe_result["success"],
                                        **identity))
        observations.append(Observation(metric="consequence_strict",
                                        outcome=probe_result.get("success_strict", False), **identity))
    return observations


def extract_observations(rows: list[dict[str, Any]]) -> list[Observation]:
    """All yes/no outcomes from stored turn records."""
    observations: list[Observation] = []
    for row in rows:
        observations.extend(observations_of_row(row))
    return observations


def count_outcomes(observations: list[Observation], metric: str, system: str,
                   seed: int | None = None, level: str | None = None) -> tuple[int, int]:
    """(outcomes that happened, outcomes possible) for one metric and system."""
    happened: int = 0
    possible: int = 0
    for observation in observations:
        if observation.metric != metric or observation.system != system:
            continue
        if seed is not None and observation.seed != seed:
            continue
        if level is not None and observation.level != level:
            continue
        possible += 1
        happened += int(observation.outcome)
    return happened, possible


def episode_counts(observations: list[Observation], metric: str, system: str) -> dict[str, tuple[int, int]]:
    """Per episode, pooled over seeds: (outcomes that happened, outcomes possible)."""
    happened: dict[str, int] = {}
    possible: dict[str, int] = {}
    for observation in observations:
        if observation.metric != metric or observation.system != system:
            continue
        happened[observation.episode] = happened.get(observation.episode, 0) + int(observation.outcome)
        possible[observation.episode] = possible.get(observation.episode, 0) + 1
    return {episode: (happened[episode], possible[episode]) for episode in possible}


def shared_episodes(counts_a: dict[str, tuple[int, int]], counts_b: dict[str, tuple[int, int]]) -> list[str]:
    """Episodes where both systems have at least one outcome for the metric, in order."""
    return sorted(episode for episode in counts_a if episode in counts_b)


def pooled_rate(counts: dict[str, tuple[int, int]], episodes: list[str]) -> float:
    """Total outcomes that happened divided by total possible, over the chosen episodes."""
    happened: int = sum(counts[episode][0] for episode in episodes)
    possible: int = sum(counts[episode][1] for episode in episodes)
    return happened / possible


def bootstrap_difference_interval(counts_a: dict[str, tuple[int, int]], counts_b: dict[str, tuple[int, int]],
                                  episodes: list[str], resamples: int = DEFAULT_RESAMPLES,
                                  confidence: float = 0.95,
                                  random_seed: int = DEFAULT_RANDOM_SEED) -> tuple[float, float]:
    """Percentile interval for the difference in pooled rates, resampling whole episodes."""
    if not episodes:
        return math.nan, math.nan
    happened_a: numpy.ndarray = numpy.array([counts_a[episode][0] for episode in episodes], dtype=float)
    possible_a: numpy.ndarray = numpy.array([counts_a[episode][1] for episode in episodes], dtype=float)
    happened_b: numpy.ndarray = numpy.array([counts_b[episode][0] for episode in episodes], dtype=float)
    possible_b: numpy.ndarray = numpy.array([counts_b[episode][1] for episode in episodes], dtype=float)
    generator: numpy.random.Generator = numpy.random.default_rng(random_seed)
    chosen: numpy.ndarray = generator.integers(0, len(episodes), size=(resamples, len(episodes)))
    rate_a: numpy.ndarray = happened_a[chosen].sum(axis=1) / possible_a[chosen].sum(axis=1)
    rate_b: numpy.ndarray = happened_b[chosen].sum(axis=1) / possible_b[chosen].sum(axis=1)
    tail: float = (1.0 - confidence) / 2.0
    low, high = numpy.quantile(rate_a - rate_b, [tail, 1.0 - tail])
    return float(low), float(high)


def signed_rank_exact_p_value(differences: list[float]) -> float:
    """Two-sided Wilcoxon signed-rank p-value, found by trying every sign pattern.

    Zero differences are dropped. With n non-zero pairs the smallest possible
    p-value is 2 / 2**n (0.0156 for 7 pairs, 0.0078 for 8), however large the
    effect is. That is why this test cannot be the main evidence with so few
    episodes. With more than 20 pairs the normal approximation is used instead.
    """
    nonzero: list[float] = [difference for difference in differences if difference != 0.0]
    if not nonzero:
        return 1.0
    if len(nonzero) > MAXIMUM_EXACT_PAIRS:
        return float(scipy_stats.wilcoxon(nonzero, method="approx").pvalue)
    ranks: list[float] = list(scipy_stats.rankdata([abs(difference) for difference in nonzero]))
    observed: float = abs(sum(rank if difference > 0 else -rank
                              for rank, difference in zip(ranks, nonzero)))
    at_least_as_extreme: int = 0
    patterns: int = 0
    for signs in itertools.product((1, -1), repeat=len(nonzero)):
        statistic: float = abs(sum(sign * rank for sign, rank in zip(signs, ranks)))
        patterns += 1
        if statistic >= observed - 1e-9:
            at_least_as_extreme += 1
    return at_least_as_extreme / patterns


def paired_outcome_counts(observations: list[Observation], metric: str,
                          system_a: str, system_b: str) -> tuple[int, int]:
    """Probes matched by (seed, episode, turn): (only system_a had it, only system_b had it)."""
    outcomes_a: dict[tuple[int, str, int], bool] = {}
    outcomes_b: dict[tuple[int, str, int], bool] = {}
    for observation in observations:
        key: tuple[int, str, int] = (observation.seed, observation.episode, observation.turn)
        if observation.metric == metric and observation.system == system_a:
            outcomes_a[key] = observation.outcome
        if observation.metric == metric and observation.system == system_b:
            outcomes_b[key] = observation.outcome
    only_a: int = sum(1 for key in outcomes_a if key in outcomes_b and outcomes_a[key] and not outcomes_b[key])
    only_b: int = sum(1 for key in outcomes_a if key in outcomes_b and outcomes_b[key] and not outcomes_a[key])
    return only_a, only_b


def mcnemar_exact_p_value(only_a_count: int, only_b_count: int) -> float:
    """Exact two-sided McNemar p-value: a binomial test on the disagreeing pairs."""
    disagreements: int = only_a_count + only_b_count
    if disagreements == 0:
        return 1.0
    return float(scipy_stats.binomtest(only_a_count, disagreements, 0.5).pvalue)


def holm_adjust(p_values: list[float]) -> list[float]:
    """Holm step-down adjustment of a family of p-values, in the original order."""
    count: int = len(p_values)
    order: list[int] = sorted(range(count), key=lambda index: p_values[index])
    adjusted: list[float] = [0.0] * count
    running_maximum: float = 0.0
    for position, index in enumerate(order):
        running_maximum = max(running_maximum, min(1.0, (count - position) * p_values[index]))
        adjusted[index] = running_maximum
    return adjusted


def compare_systems(observations: list[Observation], spec: ComparisonSpec,
                    resamples: int = DEFAULT_RESAMPLES,
                    random_seed: int = DEFAULT_RANDOM_SEED) -> ComparisonResult:
    """One paired comparison, before any multiple-comparison correction."""
    counts_a: dict[str, tuple[int, int]] = episode_counts(observations, spec.metric, spec.system_a)
    counts_b: dict[str, tuple[int, int]] = episode_counts(observations, spec.metric, spec.system_b)
    episodes: list[str] = shared_episodes(counts_a, counts_b)
    if not episodes:
        raise ValueError(f"{spec.identifier}: no episode has {spec.metric} for both systems")
    interval_low, interval_high = bootstrap_difference_interval(counts_a, counts_b, episodes,
                                                                resamples, random_seed=random_seed)
    episode_differences: list[float] = [
        counts_a[episode][0] / counts_a[episode][1] - counts_b[episode][0] / counts_b[episode][1]
        for episode in episodes
    ]
    only_a_count, only_b_count = paired_outcome_counts(observations, spec.metric,
                                                       spec.system_a, spec.system_b)
    rate_a: float = pooled_rate(counts_a, episodes)
    rate_b: float = pooled_rate(counts_b, episodes)
    return ComparisonResult(
        identifier=spec.identifier, metric=spec.metric, system_a=spec.system_a,
        system_b=spec.system_b, research_question=spec.research_question,
        episodes_used=len(episodes), rate_a=rate_a, rate_b=rate_b, difference=rate_a - rate_b,
        interval_low=interval_low, interval_high=interval_high,
        wilcoxon_p_value=signed_rank_exact_p_value(episode_differences),
        mcnemar_p_value=mcnemar_exact_p_value(only_a_count, only_b_count),
        only_a_count=only_a_count, only_b_count=only_b_count,
    )


def compare_all(observations: list[Observation],
                specs: tuple[ComparisonSpec, ...] = PRE_REGISTERED_COMPARISONS,
                resamples: int = DEFAULT_RESAMPLES,
                random_seed: int = DEFAULT_RANDOM_SEED) -> list[ComparisonResult]:
    """Every comparison in the family, with Holm-adjusted p-values across the family."""
    results: list[ComparisonResult] = [
        compare_systems(observations, spec, resamples, random_seed) for spec in specs
    ]
    wilcoxon_adjusted: list[float] = holm_adjust([result.wilcoxon_p_value for result in results])
    mcnemar_adjusted: list[float] = holm_adjust([result.mcnemar_p_value for result in results])
    return [
        replace(result, wilcoxon_p_value_holm=wilcoxon_value, mcnemar_p_value_holm=mcnemar_value)
        for result, wilcoxon_value, mcnemar_value in zip(results, wilcoxon_adjusted, mcnemar_adjusted)
    ]


def seed_agreement(observations: list[Observation], metric: str, system: str,
                   first_seed: int, second_seed: int) -> tuple[int, int]:
    """(probes with the same outcome under both seeds, probes present under both)."""
    first: dict[tuple[str, int], bool] = {}
    second: dict[tuple[str, int], bool] = {}
    for observation in observations:
        if observation.metric != metric or observation.system != system:
            continue
        key: tuple[str, int] = (observation.episode, observation.turn)
        if observation.seed == first_seed:
            first[key] = observation.outcome
        if observation.seed == second_seed:
            second[key] = observation.outcome
    shared: list[tuple[str, int]] = [key for key in first if key in second]
    matching: int = sum(1 for key in shared if first[key] == second[key])
    return matching, len(shared)


def describe_s3_behaviour(rows: list[dict[str, Any]]) -> dict[str, int]:
    """What the S3 validator did: regenerations, fallbacks and what the first drafts broke.

    Counts turns, so one turn with two leaking drafts counts once under ``first_draft_leak``.
    """
    s3_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == "S3"]
    description: dict[str, int] = {
        "turns": len(s3_rows),
        "turns_regenerated": sum(1 for row in s3_rows if row["s3_retries"] > 0),
        "retries_total": sum(row["s3_retries"] for row in s3_rows),
        "fallbacks": sum(1 for row in s3_rows if row["s3_fallback"]),
    }
    for code in ("illegal_action", "contradiction", "leak", "unknown_fact", "unknown_entity"):
        description[f"first_draft_{code}"] = sum(
            1 for row in s3_rows
            if row["s3_drafts"] and any(violation["code"] == code for violation in row["s3_drafts"][0]["violations"])
        )
    return description
