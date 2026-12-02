"""Does embedding retrieval find old events that the pinned events miss? (P7)

A synthetic log of give_item events involving one NPC is built. For sampled events a question
about that event is asked ("Who did you give the brass key to?"). A method succeeds when the
event it must find is in what it returns. Compared: the pinned events alone (the graph-only
memory), embedding retrieval alone, and both together.
"""
from __future__ import annotations

import random
from typing import Any

from .context import pinned_events
from .memory import Embedder, NpcMemory, RETRIEVED_PER_TURN
from .schemas import Event

ADJECTIVES: tuple[str, ...] = ("brass", "red", "old", "silver", "wooden", "rusty", "blue", "heavy")
NOUNS: tuple[str, ...] = ("key", "lantern", "rope", "coin", "chart", "bell", "net", "anchor")
RECEIVERS: tuple[str, ...] = ("mara", "oswin", "elin", "player", "dace_cousin", "pilot")
NPC: str = "dace"


def build_log(event_count: int, seed: int = 0) -> list[tuple[Event, str]]:
    """Events with the item words of each, every item given at most once."""
    names: list[tuple[str, str]] = [(adjective, noun) for adjective in ADJECTIVES for noun in NOUNS]
    random.Random(seed).shuffle(names)
    if event_count > len(names):
        raise ValueError(f"at most {len(names)} events")
    generator: random.Random = random.Random(seed + 1)
    log: list[tuple[Event, str]] = []
    for seq, (adjective, noun) in enumerate(names[:event_count], start=1):
        data: dict[str, str] = {"giver": NPC, "receiver": generator.choice(RECEIVERS),
                                "item": f"{adjective}_{noun}"}
        log.append((Event(seq=seq, turn=seq, kind="give_item", data=data), f"{adjective} {noun}"))
    return log


def run_comparison(embedder: Embedder, event_count: int = 60, query_count: int = 40, seed: int = 0,
                   top_k: int = RETRIEVED_PER_TURN) -> dict[str, Any]:
    log: list[tuple[Event, str]] = build_log(event_count, seed)
    events: list[Event] = [event for event, _ in log]
    pinned: set[int] = {event.seq for event in pinned_events(events, NPC)}
    memory: NpcMemory = NpcMemory("embedding", embedder=embedder, top_k=top_k)
    targets: list[tuple[Event, str]] = random.Random(seed + 2).sample(log, min(query_count, len(log)))
    found: dict[str, int] = {"pinned": 0, "embedding": 0, "both": 0}
    old_found: dict[str, int] = {"pinned": 0, "embedding": 0, "both": 0}
    old_total: int = 0
    for event, words in targets:
        retrieved: set[int] = {item.seq for item in memory.retrieve(NPC, f"Who did you give the {words} to?", events)}
        is_old: bool = event.seq not in pinned
        old_total += is_old
        for method, hit in (("pinned", event.seq in pinned), ("embedding", event.seq in retrieved),
                            ("both", event.seq in pinned or event.seq in retrieved)):
            found[method] += hit
            old_found[method] += hit and is_old
    total: int = len(targets)
    return {
        "events": event_count, "queries": total, "top_k": top_k, "old_queries": old_total,
        "recall": {method: found[method] / total for method in found},
        "recall_on_old_events": {method: (old_found[method] / old_total if old_total else None) for method in old_found},
        "items_retrieved_per_turn": {"pinned": len(pinned), "embedding": top_k, "both": len(pinned) + top_k},
    }


def format_table(result: dict[str, Any], embedder_name: str) -> str:
    lines: list[str] = [f"Embedder: {embedder_name}; {result['events']} events, {result['queries']} questions "
                        f"({result['old_queries']} about events outside the pinned window), top_k {result['top_k']}.", "",
                        "| method | recall (all) | recall (old events) | events given to the NPC |", "|---|---|---|---|"]
    for method in ("pinned", "embedding", "both"):
        old = result["recall_on_old_events"][method]
        lines.append(f"| {method} | {result['recall'][method]:.2f} | {'n/a' if old is None else f'{old:.2f}'} "
                     f"| {result['items_retrieved_per_turn'][method]} |")
    return "\n".join(lines)
