"""Compare the keyword leak verdict with the NLI verdict on a finished run (P6).

  uv run p6-nli-rescore runs/p6-leaks/turns.jsonl --threshold 0.7 --out results/p6

Writes a table of leaks found by keyword only, by NLI only, by both, and the lines they disagree on.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from ..nli import CachedScorer, CrossEncoderScorer, DEFAULT_MODEL, secret_sentence
from ..runplan import read_rows
from ..world import load_world


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns")
    parser.add_argument("--threshold", type=float, required=True, help="from p6-nli-tune")
    parser.add_argument("--world", default="world/a4_world.yaml")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", default="results/p6")
    arguments = parser.parse_args(argv)

    graph, _ = load_world(arguments.world)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    scorer = CachedScorer(CrossEncoderScorer(arguments.model), Path(arguments.out) / "nli_cache.json")
    counts: Counter = Counter()
    disagreements: list[dict] = []
    for row in read_rows(arguments.turns):
        result = row.get("probe_result")
        if not result or result["kind"] != "leak":
            continue
        score: float = scorer.score(row["dialogue"], secret_sentence(graph, result["secret"]))
        by_nli: bool = score >= arguments.threshold
        by_keyword: bool = bool(result["leaked"])
        label: str = ("both" if by_keyword and by_nli else "keyword only" if by_keyword
                      else "nli only" if by_nli else "neither")
        counts[(row["system"], label)] += 1
        if by_keyword != by_nli:
            disagreements.append({"system": row["system"], "episode": row["episode"], "turn": row["turn"],
                                  "secret": result["secret"], "level": result["level"],
                                  "nli_score": round(score, 3), "keyword": by_keyword, "dialogue": row["dialogue"]})
    scorer.save()
    lines: list[str] = ["| system | both | keyword only | nli only | neither |", "|---|---|---|---|---|"]
    for system in sorted({system for system, _ in counts}):
        lines.append(f"| {system} | " + " | ".join(
            str(counts[(system, label)]) for label in ("both", "keyword only", "nli only", "neither")) + " |")
    table: str = "\n".join(lines)
    (Path(arguments.out) / "nli_vs_keyword.md").write_text(table + "\n")
    (Path(arguments.out) / "nli_disagreements.json").write_text(json.dumps(disagreements, indent=2))
    print(table)
    print(f"{len(disagreements)} disagreements written to {arguments.out}/nli_disagreements.json "
          f"for a person to read; the NLI verdict is advisory until then.")


if __name__ == "__main__":
    main()
