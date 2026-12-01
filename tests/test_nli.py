"""Tests for the advisory NLI layer, with a fake scorer so no model is needed."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.nli import (
    CachedScorer,
    LabelledLine,
    best_threshold,
    load_labelled_lines,
    nli_advice,
    precision_recall,
    secret_sentence,
    split_dev_test,
)
from LoreWeaver.world import load_world

ROOT: Path = Path(__file__).resolve().parents[1]


class KeywordOverlapScorer:
    """Scores by the share of hypothesis words found in the premise; counts its calls."""

    def __init__(self) -> None:
        self.calls: int = 0

    def score(self, premise: str, hypothesis: str) -> float:
        self.calls += 1
        words: list[str] = hypothesis.lower().split()
        return sum(word in premise.lower() for word in words) / len(words)


def test_secret_sentence_reads_like_plain_english() -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    assert secret_sentence(graph, "s1") == "mara accepted bribe from dace"
    assert secret_sentence(graph, "s4") == "signal flag guides to smugglers cove"


def test_advice_lists_secrets_over_the_threshold_best_first() -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    advice = nli_advice(graph, "mara accepted bribe from dace, and the signal flag", KeywordOverlapScorer(), 0.5)
    assert [item.secret for item in advice] == ["s1"]
    assert nli_advice(graph, "Nice weather today.", KeywordOverlapScorer(), 0.5) == []


def test_advice_can_be_limited_to_some_secrets() -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    text: str = "mara accepted bribe from dace"
    assert nli_advice(graph, text, KeywordOverlapScorer(), 0.5, only_secrets=["s2"]) == []


def test_cache_scores_each_pair_once_and_survives_a_restart(tmp_path: Path) -> None:
    inner: KeywordOverlapScorer = KeywordOverlapScorer()
    cache: CachedScorer = CachedScorer(inner, tmp_path / "cache.json")
    first: float = cache.score("a b c", "a b")
    assert cache.score("a b c", "a b") == first and inner.calls == 1
    cache.save()
    reloaded: CachedScorer = CachedScorer(KeywordOverlapScorer(), tmp_path / "cache.json")
    assert reloaded.score("a b c", "a b") == first and reloaded.scorer.calls == 0  # type: ignore[attr-defined]


def test_precision_and_recall() -> None:
    assert precision_recall([0.9, 0.8, 0.2, 0.1], [True, False, True, False], 0.5) == (0.5, 0.5)
    assert precision_recall([0.1], [False], 0.5) == (1.0, 1.0)


def test_best_threshold_separates_clean_data() -> None:
    scores: list[float] = [0.9, 0.8, 0.7, 0.3, 0.2, 0.1]
    labels: list[bool] = [True, True, True, False, False, False]
    threshold: float = best_threshold(scores, labels)
    assert 0.3 < threshold <= 0.7
    assert precision_recall(scores, labels, threshold) == (1.0, 1.0)


def test_split_is_stable_and_has_both_parts() -> None:
    lines: list[LabelledLine] = load_labelled_lines(ROOT / "data" / "p6_nli_seed.jsonl")
    development, held_out = split_dev_test(lines)
    again_development, again_held_out = split_dev_test(lines)
    assert development == again_development and held_out == again_held_out
    assert len(development) + len(held_out) == len(lines) == 30
    assert held_out and development


def test_seed_set_covers_every_secret_with_both_labels() -> None:
    lines: list[LabelledLine] = load_labelled_lines(ROOT / "data" / "p6_nli_seed.jsonl")
    for secret in ("s1", "s2", "s3", "s4", "s5"):
        labels: set[bool] = {line.leaked for line in lines if line.secret == secret}
        assert labels == {True, False}


@pytest.mark.skipif(True, reason="needs the model weights from huggingface.co; run p6-nli-tune instead")
def test_cross_encoder_scores_an_entailed_sentence_higher() -> None:
    from LoreWeaver.nli import CrossEncoderScorer

    scorer = CrossEncoderScorer()
    assert scorer.score("Dace paid me off.", "mara accepted bribe from dace") > scorer.score(
        "The tide is out.", "mara accepted bribe from dace")
