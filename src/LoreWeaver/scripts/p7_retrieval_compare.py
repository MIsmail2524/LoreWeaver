"""Pinned events versus embedding retrieval on a synthetic event log (P7).

  uv run p7-retrieval-compare --embedder hashing            # offline stand-in
  uv sync --extra models
  uv run p7-retrieval-compare --embedder minilm --out results/p7   # real sentence model
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..memory import HashingEmbedder, SentenceTransformerEmbedder
from ..retrieval_benchmark import format_table, run_comparison


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--embedder", choices=["hashing", "minilm"], default="hashing")
    parser.add_argument("--events", type=int, default=60)
    parser.add_argument("--queries", type=int, default=40)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", default="results/p7")
    arguments = parser.parse_args(argv)
    embedder = HashingEmbedder() if arguments.embedder == "hashing" else SentenceTransformerEmbedder()
    result = run_comparison(embedder, arguments.events, arguments.queries, arguments.seed, arguments.top_k)
    table: str = format_table(result, arguments.embedder)
    Path(arguments.out).mkdir(parents=True, exist_ok=True)
    (Path(arguments.out) / f"retrieval_{arguments.embedder}.json").write_text(json.dumps(result, indent=2))
    (Path(arguments.out) / f"retrieval_{arguments.embedder}.md").write_text(table + "\n")
    print(table)


if __name__ == "__main__":
    main()
