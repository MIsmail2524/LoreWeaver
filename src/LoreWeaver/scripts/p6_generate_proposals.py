"""Ask a model for labelled test proposals to hand-check, then score the validator on them (P6).

  uv run p6-generate-proposals --category illegal_action --count 50 --out data/p6_llm_illegal_unchecked.yaml
  uv run p6-generate-proposals --category leak --count 25 --out data/p6_llm_leak_unchecked.yaml
  uv run p6-generate-proposals --category contradiction --count 25 --out data/p6_llm_contradiction_unchecked.yaml

Read every item, fix its `expect` or delete it, then set `checked: true`. Score with
`uv run p6-catch-rate <file>`. Needs an API key in .env.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from ..proposal_generation import CATEGORY_TASKS, generate
from ..world import load_world


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--category", choices=sorted(CATEGORY_TASKS), required=True)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--out", required=True)
    parser.add_argument("--world", default="world/a4_world.yaml")
    parser.add_argument("--model", default=None)
    parser.add_argument("--provider", default=None)
    arguments = parser.parse_args(argv)

    from ..llm import LLM

    graph, _ = load_world(arguments.world)
    language_model = LLM(model=arguments.model, provider=arguments.provider)
    items, dropped = generate(language_model, graph, arguments.category, arguments.count)
    Path(arguments.out).write_text(yaml.safe_dump(items, sort_keys=False, width=100))
    print(f"wrote {len(items)} items to {arguments.out}; {dropped} model outputs were unusable. "
          f"Hand-check them, then run: uv run p6-catch-rate {arguments.out}")


if __name__ == "__main__":
    main()
