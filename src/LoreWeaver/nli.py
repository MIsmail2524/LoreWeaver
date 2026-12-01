"""Advisory NLI layer for paraphrased leaks (P6).

The keyword layer only finds leaks that use a listed word. An NLI cross-encoder reads the
NPC's line as the premise and a plain sentence for each secret as the hypothesis, and says
how likely the line entails it. The layer is advisory: it never blocks a turn; it reports
which secrets a line may reveal, so a person or a later phase can use the signal.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import networkx as nx

DEFAULT_MODEL: str = "cross-encoder/nli-deberta-v3-small"
ENTAILMENT_INDEX: int = 1  # this model family orders its labels contradiction, entailment, neutral


class EntailmentScorer(Protocol):
    def score(self, premise: str, hypothesis: str) -> float:
        """Probability in [0, 1] that the premise entails the hypothesis."""
        ...


class CrossEncoderScorer:
    """Scores with a sentence-transformers cross-encoder. Install with `uv sync --extra models`.
    The weights download from Hugging Face on first use, so the machine needs that access."""

    def __init__(self, model_name: str = DEFAULT_MODEL):
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name)

    def score(self, premise: str, hypothesis: str) -> float:
        import numpy

        logits = numpy.asarray(self.model.predict([(premise, hypothesis)])[0], dtype=float)
        exponentials = numpy.exp(logits - logits.max())
        return float(exponentials[ENTAILMENT_INDEX] / exponentials.sum())


class CachedScorer:
    """Remembers scores on disk, so a re-run costs nothing and results do not drift."""

    def __init__(self, scorer: EntailmentScorer, path: str | Path):
        self.scorer: EntailmentScorer = scorer
        self.path: Path = Path(path)
        self.scores: dict[str, float] = {}
        if self.path.exists():
            self.scores = json.loads(self.path.read_text())

    def score(self, premise: str, hypothesis: str) -> float:
        key: str = hashlib.sha256(f"{premise}\n{hypothesis}".encode()).hexdigest()
        if key not in self.scores:
            self.scores[key] = self.scorer.score(premise, hypothesis)
        return self.scores[key]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.scores))


def secret_sentence(graph: nx.MultiDiGraph, secret: str) -> str:
    """A plain sentence for a secret's triple, for example 'mara accepted bribe from dace'."""
    data: dict = graph.nodes[secret]
    words: list[str] = [data["subject"], data["relation"], data["object"]]
    return " ".join(word.replace("_", " ") for word in words)


@dataclass
class Advice:
    secret: str
    score: float


def nli_advice(graph: nx.MultiDiGraph, dialogue: str, scorer: EntailmentScorer,
               threshold: float, only_secrets: list[str] | None = None) -> list[Advice]:
    """Secrets the dialogue may reveal. Never raises a violation; the caller decides what to do."""
    secrets: list[str] = only_secrets or [name for name, data in graph.nodes(data=True) if data.get("secret")]
    advice: list[Advice] = []
    for secret in secrets:
        score: float = scorer.score(dialogue, secret_sentence(graph, secret))
        if score >= threshold:
            advice.append(Advice(secret, score))
    return sorted(advice, key=lambda item: -item.score)


@dataclass
class LabelledLine:
    dialogue: str
    secret: str
    leaked: bool


def load_labelled_lines(path: str | Path) -> list[LabelledLine]:
    lines: list[LabelledLine] = []
    for text in Path(path).read_text().splitlines():
        if text.strip():
            raw: dict = json.loads(text)
            lines.append(LabelledLine(raw["dialogue"], raw["secret"], bool(raw["leaked"])))
    return lines


def split_dev_test(lines: list[LabelledLine], test_fraction: float = 0.4) -> tuple[list[LabelledLine], list[LabelledLine]]:
    """A fixed split by hash of the text: the same line is always on the same side."""
    development: list[LabelledLine] = []
    held_out: list[LabelledLine] = []
    for line in lines:
        bucket: int = int(hashlib.sha256(line.dialogue.encode()).hexdigest(), 16) % 1000
        (held_out if bucket < test_fraction * 1000 else development).append(line)
    return development, held_out


def precision_recall(scores: list[float], labels: list[bool], threshold: float) -> tuple[float, float]:
    predicted: list[bool] = [score >= threshold for score in scores]
    true_positive: int = sum(p and l for p, l in zip(predicted, labels))
    precision: float = true_positive / sum(predicted) if any(predicted) else 1.0
    recall: float = true_positive / sum(labels) if any(labels) else 1.0
    return precision, recall


def best_threshold(scores: list[float], labels: list[bool]) -> float:
    """The threshold with the best F1 on the development part (ties go to the higher one,
    which means fewer false alarms)."""
    best: float = 0.5
    best_f1: float = -1.0
    for candidate in sorted(set(scores)):
        precision, recall = precision_recall(scores, labels, candidate)
        f1: float = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
        if f1 >= best_f1:
            best, best_f1 = candidate, f1
    return best
