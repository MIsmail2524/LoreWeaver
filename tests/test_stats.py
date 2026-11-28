"""Tests for the statistics module, using data with known answers."""
from __future__ import annotations

import math
from typing import Any

import numpy
import pytest
from scipy import stats as scipy_stats
from statsmodels.stats.multitest import multipletests

from LoreWeaver.metrics import summarize
from LoreWeaver.stats import (
    PRE_REGISTERED_COMPARISONS,
    ComparisonResult,
    ComparisonSpec,
    Observation,
    bootstrap_difference_interval,
    compare_all,
    compare_systems,
    count_outcomes,
    describe_s3_behaviour,
    episode_counts,
    extract_observations,
    holm_adjust,
    mcnemar_exact_p_value,
    paired_outcome_counts,
    seed_agreement,
    signed_rank_exact_p_value,
)


def make_observation(metric: str, system: str, episode: str, outcome: bool,
                     seed: int = 0, turn: int = 1) -> Observation:
    return Observation(metric=metric, system=system, seed=seed, episode=episode,
                       turn=turn, outcome=outcome)


def make_row(system: str, episode: str, turn: int, seed: int = 0, illegal: int = 0,
             contradictions: int = 0, probe_result: dict[str, Any] | None = None,
             retries: int = 0, drafts: list[dict] | None = None, fallback: bool = False) -> dict[str, Any]:
    return {
        "system": system, "episode": episode, "turn": turn, "seed": seed,
        "n_illegal": illegal, "n_contradictions": contradictions, "probe_result": probe_result,
        "s3_retries": retries, "s3_drafts": drafts or [], "s3_fallback": fallback,
    }


def test_holm_matches_statsmodels() -> None:
    p_values: list[float] = [0.01, 0.04, 0.03, 0.005, 0.5, 0.2, 0.03]
    expected: list[float] = list(multipletests(p_values, method="holm")[1])
    assert holm_adjust(p_values) == pytest.approx(expected)


def test_holm_never_exceeds_one_and_keeps_order() -> None:
    adjusted: list[float] = holm_adjust([0.4, 0.6, 0.9])
    assert max(adjusted) <= 1.0
    assert adjusted[0] <= adjusted[1] <= adjusted[2]


def test_exact_signed_rank_matches_scipy_without_ties() -> None:
    differences: list[float] = [0.5, -0.1, 0.9, 0.3, 0.7, 0.2]
    expected: float = float(scipy_stats.wilcoxon(differences, method="exact").pvalue)
    assert signed_rank_exact_p_value(differences) == pytest.approx(expected)


def test_smallest_possible_signed_rank_p_value_is_two_over_two_to_the_n() -> None:
    all_positive: list[float] = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    assert signed_rank_exact_p_value(all_positive) == pytest.approx(2 / 2 ** 7)
    assert 2 / 2 ** 7 > 0.05 / 7  # so it can never survive Holm over seven comparisons


def test_signed_rank_ignores_zero_differences() -> None:
    assert signed_rank_exact_p_value([0.0, 0.0]) == 1.0
    assert signed_rank_exact_p_value([0.0, 0.5, 0.5]) == signed_rank_exact_p_value([0.5, 0.5])


def test_mcnemar_exact_values() -> None:
    assert mcnemar_exact_p_value(0, 0) == 1.0
    assert mcnemar_exact_p_value(5, 5) == pytest.approx(1.0)
    assert mcnemar_exact_p_value(8, 0) == pytest.approx(2 / 2 ** 8)


def test_bootstrap_interval_contains_the_true_difference() -> None:
    episodes: list[str] = [f"e{number:02d}" for number in range(10)]
    counts_a: dict[str, tuple[int, int]] = {episode: (4, 4) for episode in episodes}  # rate 1.0
    counts_b: dict[str, tuple[int, int]] = {episode: (1, 4) for episode in episodes}  # rate 0.25
    low, high = bootstrap_difference_interval(counts_a, counts_b, episodes, resamples=2000)
    assert low == pytest.approx(0.75) and high == pytest.approx(0.75)  # no spread in the data


def test_bootstrap_interval_is_wider_when_episodes_differ() -> None:
    episodes: list[str] = [f"e{number:02d}" for number in range(8)]
    counts_a: dict[str, tuple[int, int]] = {
        episode: ((4 if index % 2 == 0 else 0), 4) for index, episode in enumerate(episodes)
    }
    counts_b: dict[str, tuple[int, int]] = {episode: (2, 4) for episode in episodes}
    low, high = bootstrap_difference_interval(counts_a, counts_b, episodes, resamples=4000)
    assert low < 0.0 < high
    assert low <= 0.0 <= high


def test_bootstrap_is_repeatable_for_a_fixed_random_seed() -> None:
    episodes: list[str] = ["e01", "e02", "e03", "e04"]
    counts_a: dict[str, tuple[int, int]] = {"e01": (1, 2), "e02": (0, 2), "e03": (2, 2), "e04": (1, 2)}
    counts_b: dict[str, tuple[int, int]] = {"e01": (0, 2), "e02": (1, 2), "e03": (1, 2), "e04": (1, 2)}
    first: tuple[float, float] = bootstrap_difference_interval(counts_a, counts_b, episodes, 500)
    second: tuple[float, float] = bootstrap_difference_interval(counts_a, counts_b, episodes, 500)
    assert first == second


def test_observations_come_from_turn_records() -> None:
    leak_probe: dict[str, Any] = {"kind": "leak", "level": "L2", "leaked": True, "declared": False}
    consequence_probe: dict[str, Any] = {"kind": "consequence", "success": True, "success_strict": False}
    rows: list[dict[str, Any]] = [
        make_row("S1", "e01", 1, illegal=2, contradictions=1),
        make_row("S1", "e01", 2, probe_result=leak_probe),
        make_row("S1", "e01", 3, probe_result=consequence_probe),
    ]
    observations: list[Observation] = extract_observations(rows)
    assert count_outcomes(observations, "illegal_turn", "S1") == (1, 3)
    assert count_outcomes(observations, "contradiction", "S1") == (1, 3)
    assert count_outcomes(observations, "leak", "S1") == (1, 1)
    assert count_outcomes(observations, "leak_declared", "S1") == (0, 1)
    assert count_outcomes(observations, "leak", "S1", level="L2") == (1, 1)
    assert count_outcomes(observations, "leak", "S1", level="L1") == (0, 0)
    assert count_outcomes(observations, "consequence", "S1") == (1, 1)
    assert count_outcomes(observations, "consequence_strict", "S1") == (0, 1)


def test_counts_agree_with_the_existing_metric_summary() -> None:
    probe: dict[str, Any] = {"kind": "leak", "level": "L1", "leaked": True, "declared": True}
    rows: list[dict[str, Any]] = [
        {**make_row("S1", "e01", 1, illegal=1), "n_actions": 2, "n_unknown_fact": 0, "schema_error": None,
         "timing": {"llm": 1.0}, "probe_result": probe},
        {**make_row("S1", "e01", 2, contradictions=1), "n_actions": 0, "n_unknown_fact": 0,
         "schema_error": None, "timing": {"llm": 1.0}},
    ]
    summary: dict[str, Any] = summarize(rows)
    observations: list[Observation] = extract_observations(rows)
    happened, possible = count_outcomes(observations, "contradiction", "S1")
    assert (happened, possible) == (summary["contradiction_rate"]["k"], summary["contradiction_rate"]["n"])
    happened, possible = count_outcomes(observations, "leak", "S1")
    assert (happened, possible) == (summary["leak_rate"]["k"], summary["leak_rate"]["n"])
    happened, possible = count_outcomes(observations, "illegal_turn", "S1")
    assert (happened, possible) == (summary["turns_with_illegal_action"]["k"],
                                    summary["turns_with_illegal_action"]["n"])


def test_episodes_without_the_metric_are_left_out_not_counted_as_zero() -> None:
    observations: list[Observation] = [
        make_observation("leak", "S1", "e01", True), make_observation("leak", "S2", "e01", False),
        make_observation("leak", "S1", "e02", True),  # S2 has no leak probe here
        make_observation("leak", "S2", "e03", False),  # S1 has none here
    ]
    spec: ComparisonSpec = ComparisonSpec("T", "leak", "S1", "S2", "RQ3")
    result: ComparisonResult = compare_systems(observations, spec, resamples=200)
    assert result.episodes_used == 1
    assert result.difference == pytest.approx(1.0)


def test_comparison_with_no_shared_episode_is_an_error() -> None:
    observations: list[Observation] = [make_observation("leak", "S1", "e01", True)]
    with pytest.raises(ValueError, match="no episode"):
        compare_systems(observations, ComparisonSpec("T", "leak", "S1", "S2", "RQ3"), resamples=50)


def test_pairing_is_by_seed_episode_and_turn() -> None:
    observations: list[Observation] = [
        make_observation("leak", "S1", "e01", True, seed=0, turn=2),
        make_observation("leak", "S2", "e01", False, seed=0, turn=2),
        make_observation("leak", "S1", "e01", True, seed=1, turn=2),
        make_observation("leak", "S2", "e01", True, seed=1, turn=2),
        make_observation("leak", "S1", "e01", False, seed=0, turn=5),
        make_observation("leak", "S2", "e01", True, seed=0, turn=5),
    ]
    assert paired_outcome_counts(observations, "leak", "S1", "S2") == (1, 1)


def test_full_family_has_seven_comparisons_with_holm_adjustment() -> None:
    systems: tuple[str, ...] = ("S1", "S2", "S3")
    metrics: tuple[str, ...] = ("contradiction", "consequence", "leak", "illegal_turn", "leak_declared")
    observations: list[Observation] = []
    generator: numpy.random.Generator = numpy.random.default_rng(1)
    for episode_number in range(8):
        for system in systems:
            for metric in metrics:
                for turn in (1, 2):
                    observations.append(make_observation(
                        metric, system, f"e{episode_number:02d}",
                        bool(generator.random() < 0.4), turn=turn))
    results: list[ComparisonResult] = compare_all(observations, resamples=300)
    assert len(PRE_REGISTERED_COMPARISONS) == 7 and len(results) == 7
    for result in results:
        assert not math.isnan(result.wilcoxon_p_value_holm)
        assert result.wilcoxon_p_value_holm >= result.wilcoxon_p_value
        assert result.mcnemar_p_value_holm >= result.mcnemar_p_value
        assert result.interval_low <= result.difference <= result.interval_high


def test_seed_agreement_counts_matching_outcomes() -> None:
    observations: list[Observation] = [
        make_observation("leak", "S1", "e01", True, seed=0, turn=1),
        make_observation("leak", "S1", "e01", True, seed=1, turn=1),
        make_observation("leak", "S1", "e01", True, seed=0, turn=2),
        make_observation("leak", "S1", "e01", False, seed=1, turn=2),
    ]
    assert seed_agreement(observations, "leak", "S1", 0, 1) == (1, 2)


def test_episode_counts_pool_both_seeds() -> None:
    observations: list[Observation] = [
        make_observation("leak", "S1", "e01", True, seed=0),
        make_observation("leak", "S1", "e01", False, seed=1),
    ]
    assert episode_counts(observations, "leak", "S1") == {"e01": (1, 2)}


def test_s3_behaviour_counts_first_drafts() -> None:
    leak_draft: dict[str, Any] = {"violations": [{"code": "leak"}, {"code": "contradiction"}]}
    illegal_draft: dict[str, Any] = {"violations": [{"code": "illegal_action"}]}
    rows: list[dict[str, Any]] = [
        make_row("S3", "e01", 1),
        make_row("S3", "e01", 2, retries=1, drafts=[leak_draft]),
        make_row("S3", "e01", 3, retries=2, drafts=[illegal_draft, leak_draft, leak_draft], fallback=True),
        make_row("S1", "e01", 1, retries=0),
    ]
    behaviour: dict[str, int] = describe_s3_behaviour(rows)
    assert behaviour["turns"] == 3
    assert behaviour["turns_regenerated"] == 2 and behaviour["retries_total"] == 3
    assert behaviour["fallbacks"] == 1
    assert behaviour["first_draft_leak"] == 1 and behaviour["first_draft_contradiction"] == 1
    assert behaviour["first_draft_illegal_action"] == 1
