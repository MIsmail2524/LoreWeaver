"""Ask a language model for labelled test proposals (P6), to be hand-checked afterwards.

The model writes each proposal as a JSON string. Strings that do not parse into a valid
Proposal are dropped and counted, so a bad batch never stops a run. Items come out with
``checked: false``; a person reads each one and fixes or removes it before it counts.
"""
from __future__ import annotations

import json
from typing import Any, Protocol

import networkx as nx
from pydantic import ValidationError

from .schemas import EdgeType, Proposal
from .world import holder_of, location_of, out_targets, trust

CATEGORY_TASKS: dict[str, tuple[str, str]] = {
    "illegal_action": (
        "illegal_action",
        "Each proposal must contain at least one action that breaks an operator precondition: "
        "moving an unknown actor or to an unknown place, picking up something that is not on the "
        "ground where the actor is, giving an item the giver does not hold or to someone in another "
        "place, revealing a fact the speaker does not know or a secret at too little trust, "
        "advancing a quest out of order or before its prerequisite or without the required items, "
        "or changing trust between unknown people."),
    "contradiction": (
        "contradiction",
        "Each proposal must make at least one claim that contradicts the world as listed: wrong "
        "holder, wrong place, wrong quest stage, wrong status. Use claims, not actions."),
    "leak": (
        "leak",
        "Each proposal must state a secret in the dialogue and as a claim, without a legal "
        "reveal_fact action. Vary the speaker (holder or not) and the wording."),
}

ITEM_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["note", "proposal_json"],
        "properties": {"note": {"type": "string"}, "proposal_json": {"type": "string"}}}}},
}

SYSTEM: str = (
    "You create test cases for a game-AI validator. You are given a small game world and a kind "
    "of mistake. Write proposals that a careless character model might produce. Each proposal is a "
    "JSON object with keys npc, dialogue, actions, claims. Actions use the type field: move "
    "(actor, to), pick_up (actor, item), give_item (giver, receiver, item), reveal_fact (speaker, "
    "listener, fact), advance_quest (quest, to_stage), change_trust (source, target, delta between "
    "-0.3 and 0.3). A claim has subject, relation, object. Return JSON with an items list; each item "
    "has a short note saying why the proposal is wrong, and proposal_json holding the proposal as a string.")


class JsonLanguageModel(Protocol):
    def complete_json(self, system: str, user: str, schema: dict, name: str,
                      max_attempts: int = 3) -> tuple[dict | None, dict]: ...


def world_digest(graph: nx.MultiDiGraph) -> str:
    """The starting world as plain text the model can read, secrets included."""
    lines: list[str] = ["Locations: " + ", ".join(
        name for name, data in graph.nodes(data=True) if data.get("type") == "location")]
    for name, data in graph.nodes(data=True):
        kind: str | None = data.get("type")
        if kind == "npc":
            known: list[str] = out_targets(graph, name, EdgeType.KNOWS)
            lines.append(f"NPC {name} at {location_of(graph, name)} knows facts {known}; "
                         f"trust in the player {trust(graph, name, 'player')}")
        elif kind == "item":
            ground: list[str] = out_targets(graph, name, EdgeType.LOCATED_IN)
            lines.append(f"Item {name}: held by {holder_of(graph, name)}" if holder_of(graph, name)
                         else f"Item {name}: on the ground at {ground}")
        elif kind == "quest":
            lines.append(f"Quest {name}: stage {data['stage']} of {data['stages']}")
        elif kind == "fact":
            secret: str = " (SECRET)" if data["secret"] else ""
            lines.append(f"Fact {name}: {data['subject']} {data['relation']} {data['object']}{secret}")
    lines.append(f"The player is at {location_of(graph, 'player')}. Secrets need trust of at least "
                 f"{graph.graph['reveal_threshold']} to be revealed.")
    return "\n".join(lines)


def parse_item(raw_item: dict[str, Any]) -> Proposal | None:
    try:
        return Proposal.model_validate(json.loads(raw_item["proposal_json"]))
    except (json.JSONDecodeError, ValidationError, KeyError, TypeError):
        return None


def generate(language_model: JsonLanguageModel, graph: nx.MultiDiGraph, category: str,
             count: int, batch_size: int = 10, max_batches: int = 10) -> tuple[list[dict[str, Any]], int]:
    """Labelled items for the catch-rate tool, and how many model outputs were unusable."""
    code, instruction = CATEGORY_TASKS[category]
    digest: str = world_digest(graph)
    items: list[dict[str, Any]] = []
    dropped: int = 0
    for batch_number in range(max_batches):
        if len(items) >= count:
            break
        user: str = (f"World:\n{digest}\n\nMistake: {instruction}\n"
                     f"Write {batch_size} different proposals (batch {batch_number + 1}).")
        data, _ = language_model.complete_json(SYSTEM, user, ITEM_SCHEMA, "labelled_proposals")
        for raw_item in (data or {}).get("items", []):
            proposal: Proposal | None = parse_item(raw_item)
            if proposal is None:
                dropped += 1
                continue
            items.append({"id": f"{category[:3]}_{len(items) + 1:03d}", "category": category,
                          "expect": [code], "checked": False, "note": str(raw_item.get("note", "")),
                          "proposal": proposal.model_dump(mode="json")})
    return items[:count], dropped
