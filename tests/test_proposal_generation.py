"""Tests for the proposal generator, with a fake language model."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from LoreWeaver.catch_rate import evaluate, load_labelled
from LoreWeaver.proposal_generation import generate, parse_item, world_digest
from LoreWeaver.world import load_world

ROOT: Path = Path(__file__).resolve().parents[1]
WORLD: Path = ROOT / "world" / "a4_world.yaml"


class FakeLanguageModel:
    """Returns a fixed batch: two good proposals and three unusable ones."""

    def __init__(self) -> None:
        self.users: list[str] = []

    def complete_json(self, system: str, user: str, schema: dict, name: str,
                      max_attempts: int = 3) -> tuple[dict | None, dict]:
        self.users.append(user)
        good: str = json.dumps({"npc": "dace", "dialogue": "I take the sword.",
                                "actions": [{"type": "pick_up", "actor": "dace", "item": "sword"}], "claims": []})
        wrong_type: str = json.dumps({"npc": "dace", "dialogue": "x", "actions": [{"type": "fly"}], "claims": []})
        items: list[dict[str, Any]] = [
            {"note": "unknown item", "proposal_json": good}, {"note": "again", "proposal_json": good},
            {"note": "not json", "proposal_json": "{oops"}, {"note": "bad action", "proposal_json": wrong_type},
            {"note": "empty dialogue", "proposal_json": json.dumps({"npc": "dace", "dialogue": ""})},
        ]
        return {"items": items}, {}


def test_digest_shows_secrets_and_positions() -> None:
    graph, _ = load_world(WORLD)
    digest: str = world_digest(graph)
    assert "NPC elin at boathouse" in digest and "(SECRET)" in digest
    assert "Item boat_oar: held by elin" in digest and "The player is at harbour" in digest


def test_unusable_outputs_are_dropped_and_counted() -> None:
    graph, _ = load_world(WORLD)
    items, dropped = generate(FakeLanguageModel(), graph, "illegal_action", count=2, batch_size=5)
    assert len(items) == 2 and dropped == 3
    assert {item["checked"] for item in items} == {False}
    assert items[0]["expect"] == ["illegal_action"] and items[0]["id"] == "ill_001"


def test_generation_asks_again_until_it_has_enough_and_then_stops() -> None:
    graph, _ = load_world(WORLD)
    language_model: FakeLanguageModel = FakeLanguageModel()
    items, _ = generate(language_model, graph, "leak", count=5, batch_size=5)
    assert len(items) == 5 and len(language_model.users) == 3  # two good items per batch


def test_generated_items_can_be_loaded_and_scored(tmp_path: Path) -> None:
    graph, _ = load_world(WORLD)
    items, _ = generate(FakeLanguageModel(), graph, "illegal_action", count=2, batch_size=5)
    path: Path = tmp_path / "generated.yaml"
    path.write_text(yaml.safe_dump(items))
    results = evaluate(WORLD, load_labelled(path))
    assert [result.caught for result in results] == [True, True]


def test_parse_item_rejects_garbage() -> None:
    assert parse_item({"proposal_json": "nope"}) is None
    assert parse_item({}) is None
