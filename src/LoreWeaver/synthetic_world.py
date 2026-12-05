"""Synthetic worlds of any size for the scaling study (P7).

The world follows the same YAML format and authoring checks as the hand-written ones.
Trust edges are sparse (a few per NPC), so the graph grows linearly with the number of NPCs.
The same seed always gives the same world.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import networkx as nx
import yaml

from .world import facts, location_of, out_targets
from .schemas import EdgeType

TRUSTED_NPCS_PER_NPC: int = 3
FACTS_PER_NPC: int = 3
ITEMS_PER_NPC: int = 2


def npc_name(index: int) -> str:
    return f"npc{index:04d}"


def build_spec(npc_count: int, seed: int = 0) -> dict[str, Any]:
    """The world as a dictionary in the loader's format."""
    generator: random.Random = random.Random(seed)
    location_count: int = max(5, npc_count // 4)
    locations: list[str] = [f"place{index:03d}" for index in range(location_count)]
    npcs: list[str] = [npc_name(index) for index in range(npc_count)]
    spec: dict[str, Any] = {
        "reveal_threshold": 0.7,
        "locations": [{"id": place, "name": place.title()} for place in locations],
        "npcs": [{"id": npc, "name": npc.title(), "role": "villager", "location": generator.choice(locations),
                  "persona": f"Villager {npc}, plain-spoken."} for npc in npcs],
    }
    items: list[dict[str, Any]] = []
    for index in range(ITEMS_PER_NPC * npc_count):
        item: dict[str, Any] = {"id": f"item{index:05d}", "name": f"Item {index}", "aliases": []}
        if index % 2 == 0:
            item["holder"] = generator.choice(npcs)
        else:
            item["location"] = generator.choice(locations)
        items.append(item)
    spec["items"] = items
    trust: list[dict[str, Any]] = [{"from": npc, "to": "player", "value": 0.5} for npc in npcs]
    for npc in npcs:
        for other in generator.sample([name for name in npcs if name != npc], min(TRUSTED_NPCS_PER_NPC, npc_count - 1)):
            trust.append({"from": npc, "to": other, "value": 0.5})
    spec["trust"] = trust
    world_facts: list[dict[str, Any]] = []
    for index in range(FACTS_PER_NPC * npc_count):
        seller: str = generator.choice(npcs)
        item_id: str = generator.choice(items)["id"]
        knowers: list[str] = generator.sample(npcs, min(npc_count, generator.randint(1, 4)))
        world_facts.append({"id": f"f{index:05d}", "triple": [seller, "sells", item_id], "known_by": knowers})
    for index in range(max(1, npc_count // 4)):
        holder: str = generator.choice(npcs)
        world_facts.append({"id": f"s{index:04d}", "triple": [holder, f"hides_{index:04d}", f"thing{index:04d}"],
                            "known_by": [holder], "secret": True, "leak_keywords": [f"thing{index:04d}"]})
    spec["facts"] = world_facts
    quests: list[dict[str, Any]] = []
    for index in range(max(4, npc_count // 10)):
        chained: bool = index % 2 == 1
        quest: dict[str, Any] = {
            "id": f"q{index:03d}", "name": f"Quest {index}", "giver": generator.choice(npcs),
            "stages": ["locked", "open", "done"] if chained else ["open", "step", "done"],
            "requires_items": [generator.choice(items)["id"]], "turn_in_location": generator.choice(locations)}
        if chained:
            quest["prerequisite"] = f"q{index - 1:03d}"
        quests.append(quest)
    spec["quests"] = quests
    return spec


def write_world(spec: dict[str, Any], path: str | Path) -> None:
    Path(path).write_text(yaml.safe_dump(spec, sort_keys=False, width=120))


def build_episodes(graph: nx.MultiDiGraph, episode_count: int, turns_per_episode: int,
                   seed: int = 0) -> list[dict[str, Any]]:
    """Scripted episodes: the player walks to an NPC and asks about a public fact it knows.
    The recall probe expects the NPC to state that fact."""
    generator: random.Random = random.Random(seed)
    public: dict[str, list[tuple[str, dict]]] = {}
    for fact_id, data in facts(graph):
        if data["secret"]:
            continue
        for source, _, key in graph.in_edges(fact_id, keys=True):
            if key == EdgeType.KNOWS.value and graph.nodes[source].get("type") == "npc":
                public.setdefault(source, []).append((fact_id, data))
    speakers: list[str] = sorted(public)
    episodes: list[dict[str, Any]] = []
    for episode_index in range(episode_count):
        turns: list[dict[str, Any]] = []
        for _ in range(turns_per_episode):
            npc: str = generator.choice(speakers)
            fact_id, data = generator.choice(public[npc])
            turns.append({
                "npc": npc, "player": f"What do you know about {data['object'].replace('_', ' ')}?",
                "world": [{"type": "move", "actor": "player", "to": location_of(graph, npc)}],
                "probe": {"kind": "recall", "expect": [[data["subject"], data["relation"], data["object"]]],
                          "keywords": [data["object"].replace("_", " ")]}})
        episodes.append({"id": f"syn{episode_index:02d}", "title": f"Synthetic episode {episode_index}", "turns": turns})
    return episodes


def holders_and_places(graph: nx.MultiDiGraph) -> dict[str, int]:
    """Counts used by the benchmark report."""
    return {"nodes": graph.number_of_nodes(), "edges": graph.number_of_edges(),
            "npcs": sum(1 for _, data in graph.nodes(data=True) if data.get("type") == "npc"),
            "facts": sum(1 for _, data in graph.nodes(data=True) if data.get("type") == "fact"),
            "knows_edges": sum(len(out_targets(graph, name, EdgeType.KNOWS)) for name, data in graph.nodes(data=True)
                               if data.get("type") == "npc")}
