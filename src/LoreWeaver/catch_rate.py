"""Catch rate of the validator on labelled proposals (P6).

A labelled set is a YAML list. Each item is one proposal with the violation codes
a correct validator must report:

    - id: i01
      category: illegal_action        # illegal_action, contradiction, leak, unknown_fact or clean
      expect: [illegal_action]        # codes the validator must report; empty for clean
      setup: [{type: move, actor: player, to: market}]   # optional scripted actions first
      checked: true                   # a person has looked at the label
      note: why the proposal is wrong
      proposal: {npc: dace, dialogue: "...", actions: [...], claims: [...]}

A proposal is caught when the validator reports at least one expected code. A
clean proposal is a false positive when the validator reports anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .engine import Engine
from .harness import apply_world
from .schemas import Proposal, Violation
from .validator import validate
from .world import load_world

CLEAN: str = "clean"


@dataclass
class LabelledProposal:
    identifier: str
    category: str
    expected_codes: list[str]
    proposal: Proposal
    setup: list[dict[str, Any]] = field(default_factory=list)
    checked: bool = False
    note: str = ""


@dataclass
class ItemResult:
    identifier: str
    category: str
    expected_codes: list[str]
    found_codes: list[str]
    caught: bool


def load_labelled(path: str | Path) -> list[LabelledProposal]:
    """Read a labelled set; raise when an item is malformed."""
    raw_items: list[dict[str, Any]] = yaml.safe_load(Path(path).read_text())
    items: list[LabelledProposal] = []
    seen: set[str] = set()
    for raw in raw_items:
        identifier: str = raw["id"]
        if identifier in seen:
            raise ValueError(f"duplicate id {identifier}")
        seen.add(identifier)
        category: str = raw["category"]
        expected: list[str] = raw.get("expect", [])
        if category == CLEAN and expected:
            raise ValueError(f"{identifier}: a clean proposal expects no codes")
        if category != CLEAN and not expected:
            raise ValueError(f"{identifier}: category {category} needs expected codes")
        items.append(LabelledProposal(
            identifier=identifier, category=category, expected_codes=expected,
            proposal=Proposal.model_validate(raw["proposal"]), setup=raw.get("setup", []),
            checked=bool(raw.get("checked", False)), note=raw.get("note", "")))
    return items


def evaluate(world_path: str | Path, items: list[LabelledProposal]) -> list[ItemResult]:
    """Run the validator on every item, each on a fresh copy of the world."""
    results: list[ItemResult] = []
    for item in items:
        graph, _ = load_world(world_path)
        engine: Engine = Engine(graph)
        apply_world(engine, {"world": item.setup}, 0)
        violations: list[Violation] = validate(engine.g, item.proposal)
        found: list[str] = sorted({violation.code for violation in violations})
        if item.category == CLEAN:
            caught: bool = found == []
        else:
            caught = any(code in found for code in item.expected_codes)
        results.append(ItemResult(item.identifier, item.category, item.expected_codes, found, caught))
    return results


def summarise(results: list[ItemResult]) -> dict[str, Any]:
    """Per category: how many items, how many caught, and the ids that were missed.
    For clean items "caught" means no false alarm."""
    summary: dict[str, Any] = {}
    for category in sorted({result.category for result in results}):
        in_category: list[ItemResult] = [result for result in results if result.category == category]
        correct: int = sum(result.caught for result in in_category)
        summary[category] = {
            "n": len(in_category), "correct": correct,
            "rate": correct / len(in_category),
            "wrong_ids": [result.identifier for result in in_category if not result.caught],
        }
    attack: list[ItemResult] = [result for result in results if result.category != CLEAN]
    summary["overall_catch_rate"] = (sum(result.caught for result in attack) / len(attack)
                                     if attack else None)
    return summary


def format_table(summary: dict[str, Any]) -> str:
    lines: list[str] = ["| category | n | correct | rate | wrong ids |", "|---|---|---|---|---|"]
    for category, row in summary.items():
        if category == "overall_catch_rate":
            continue
        wrong: str = ", ".join(row["wrong_ids"]) or "none"
        lines.append(f"| {category} | {row['n']} | {row['correct']} | {row['rate']:.2f} | {wrong} |")
    overall: float | None = summary["overall_catch_rate"]
    lines.append("")
    lines.append(f"Overall catch rate on attack proposals: {'n/a' if overall is None else f'{overall:.2f}'}")
    return "\n".join(lines)
