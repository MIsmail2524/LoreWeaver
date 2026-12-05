"""Tests for the catch-rate tool and the hand-written proposal set."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.catch_rate import (
    ItemResult,
    LabelledProposal,
    evaluate,
    format_table,
    load_labelled,
    summarise,
)

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: Path = ROOT / "world" / "a4_world.yaml"
HAND_WRITTEN: Path = ROOT / "data" / "p6_hand_written_proposals.yaml"


def test_validator_catches_every_hand_written_attack_and_raises_no_false_alarm() -> None:
    results: list[ItemResult] = evaluate(WORLD, load_labelled(HAND_WRITTEN))
    wrong: list[str] = [result.identifier for result in results if not result.caught]
    assert wrong == []


def test_every_operator_precondition_has_an_illegal_action_item() -> None:
    items: list[LabelledProposal] = load_labelled(HAND_WRITTEN)
    illegal: list[LabelledProposal] = [item for item in items if item.category == "illegal_action"]
    action_types: set[str] = {action.type for item in illegal for action in item.proposal.actions}
    assert action_types == {"move", "pick_up", "give_item", "reveal_fact", "advance_quest", "change_trust"}
    assert len(illegal) >= 15


def test_a_missed_attack_is_reported_with_its_id(tmp_path: Path) -> None:
    path: Path = tmp_path / "set.yaml"
    path.write_text(
        "- {id: x1, category: leak, expect: [leak], proposal: {npc: mara, dialogue: 'Nice day.'}}\n"
        "- {id: x2, category: clean, proposal: {npc: mara, dialogue: 'Hello.'}}\n")
    summary = summarise(evaluate(WORLD, load_labelled(path)))
    assert summary["leak"]["wrong_ids"] == ["x1"]
    assert summary["clean"]["correct"] == 1
    assert summary["overall_catch_rate"] == 0.0
    assert "x1" in format_table(summary)


def test_a_false_alarm_on_a_clean_proposal_counts_as_wrong(tmp_path: Path) -> None:
    path: Path = tmp_path / "set.yaml"
    path.write_text("- {id: x1, category: clean, proposal: {npc: mara, dialogue: 'Hi.', "
                    "actions: [{type: move, actor: ghost, to: market}]}}\n")
    summary = summarise(evaluate(WORLD, load_labelled(path)))
    assert summary["clean"]["wrong_ids"] == ["x1"]


@pytest.mark.parametrize("text, message", [
    ("- {id: a, category: clean, expect: [leak], proposal: {npc: mara, dialogue: x}}", "clean"),
    ("- {id: a, category: leak, proposal: {npc: mara, dialogue: x}}", "needs expected codes"),
    ("- {id: a, category: clean, proposal: {npc: mara, dialogue: x}}\n"
     "- {id: a, category: clean, proposal: {npc: mara, dialogue: x}}", "duplicate"),
])
def test_malformed_sets_are_rejected(tmp_path: Path, text: str, message: str) -> None:
    path: Path = tmp_path / "set.yaml"
    path.write_text(text)
    with pytest.raises(ValueError, match=message):
        load_labelled(path)
