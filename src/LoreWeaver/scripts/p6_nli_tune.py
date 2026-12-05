"""Tune the NLI threshold on the development part of a labelled set and report the held-out part (P6).

  uv sync --extra models
  uv run p6-nli-tune data/p6_nli_seed.jsonl --out results/p6
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..nli import (CachedScorer, CrossEncoderScorer, DEFAULT_MODEL, LabelledLine, best_threshold,
                   load_labelled_lines, precision_recall, secret_sentence, split_dev_test)
from ..world import load_world


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labelled_lines", help="JSONL with dialogue, secret, leaked")
    parser.add_argument("--world", default="world/a4_world.yaml")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", default="results/p6")
    parser.add_argument("--test-fraction", type=float, default=0.4)
    arguments = parser.parse_args(argv)

    graph, _ = load_world(arguments.world)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    scorer = CachedScorer(CrossEncoderScorer(arguments.model), Path(arguments.out) / "nli_cache.json")
    lines: list[LabelledLine] = load_labelled_lines(arguments.labelled_lines)
    development, held_out = split_dev_test(lines, arguments.test_fraction)

    def scores_of(part: list[LabelledLine]) -> list[float]:
        return [scorer.score(line.dialogue, secret_sentence(graph, line.secret)) for line in part]

    development_scores = scores_of(development)
    threshold = best_threshold(development_scores, [line.leaked for line in development])
    held_out_scores = scores_of(held_out)
    precision, recall = precision_recall(held_out_scores, [line.leaked for line in held_out], threshold)
    scorer.save()
    report = {"model": arguments.model, "threshold": threshold, "development_lines": len(development),
              "held_out_lines": len(held_out), "held_out_precision": precision, "held_out_recall": recall}
    (Path(arguments.out) / "nli_threshold.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
