"""Human rating pilot (P8).

  uv run p8-rating sample --turns runs/a4-main/turns.jsonl --count 20 --out results/a4/rating
      -> rater_a.csv and rater_b.csv (send one to each rater), key.csv (keep it away from them)
  uv run p8-rating judge --dir results/a4/rating        # optional LLM judge, needs an API key
  uv run p8-rating agree --dir results/a4/rating        # after both raters filled in yes/no
"""
from __future__ import annotations

import argparse
from pathlib import Path

from ..llm_judge import judge_sheet
from ..rating import build_report, disagreement_log, format_report, sample_items, write_sheets
from ..runplan import read_rows
from ..world import load_world


def sample(arguments: argparse.Namespace) -> None:
    graph, _ = load_world(arguments.world)
    items = sample_items(read_rows(Path(arguments.turns)), arguments.count, arguments.seed)
    write_sheets(graph, items, arguments.out)
    print(f"wrote {len(items)} items to {arguments.out}: rater_a.csv, rater_b.csv, key.csv")


def judge(arguments: argparse.Namespace) -> None:
    from ..llm import LLM

    language_model = LLM(model=arguments.model, provider=arguments.provider, temperature=0.0)
    count = judge_sheet(language_model, Path(arguments.dir) / "rater_a.csv", Path(arguments.dir) / "llm_labels.csv")
    print(f"judged {count} items; wrote {arguments.dir}/llm_labels.csv")


def agree(arguments: argparse.Namespace) -> None:
    report = format_report(build_report(arguments.dir))
    (Path(arguments.dir) / "agreement.md").write_text(report + "\n")
    log = disagreement_log(arguments.dir)
    (Path(arguments.dir) / "disagreement_log.md").write_text(log + "\n")
    print(report)
    print("\nDisagreements (also in disagreement_log.md):\n" + log)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sample_parser = commands.add_parser("sample")
    sample_parser.add_argument("--turns", required=True)
    sample_parser.add_argument("--count", type=int, default=20)
    sample_parser.add_argument("--seed", type=int, default=0)
    sample_parser.add_argument("--world", default="world/a4_world.yaml")
    sample_parser.add_argument("--out", default="results/a4/rating")
    sample_parser.set_defaults(handler=sample)
    judge_parser = commands.add_parser("judge")
    judge_parser.add_argument("--dir", default="results/a4/rating")
    judge_parser.add_argument("--model", default=None)
    judge_parser.add_argument("--provider", default=None)
    judge_parser.set_defaults(handler=judge)
    agree_parser = commands.add_parser("agree")
    agree_parser.add_argument("--dir", default="results/a4/rating")
    agree_parser.set_defaults(handler=agree)
    arguments = parser.parse_args(argv)
    arguments.handler(arguments)


if __name__ == "__main__":
    main()
