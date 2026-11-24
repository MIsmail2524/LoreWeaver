"""Per-NPC context builder for S2/S3 (decision D6).

Applied before generation: the NPC only ever sees facts it knows, its 2-hop
neighbourhood (from itself and its location), and its last pinned events.
"""
from __future__ import annotations

import networkx as nx

from .schemas import EdgeType as E, Event, NodeType as N
from .world import fact_valid, location_of, out_targets

PINNED_PER_NPC = 10


def knowledge_view(g: nx.MultiDiGraph, npc: str) -> list[dict]:
    return [
        {"id": f, **{k: g.nodes[f][k] for k in ("subject", "relation", "object", "secret")}}
        for f in out_targets(g, npc, E.KNOWS) if fact_valid(g, f)
    ]


def neighbourhood(g: nx.MultiDiGraph, npc: str, radius: int = 2) -> list[tuple]:
    """Edges within ``radius`` hops of the NPC and its location, minus fact nodes
    the NPC does not know (so secrets cannot enter the prompt by traversal)."""
    known = set(out_targets(g, npc, E.KNOWS))
    centres = [npc] + ([location_of(g, npc)] if location_of(g, npc) else [])
    keep = set()
    for c in centres:
        keep |= set(nx.ego_graph(g, c, radius=radius, undirected=True).nodes)
    keep = {n for n in keep if g.nodes[n].get("type") != N.FACT.value or n in known}
    sub = g.subgraph(keep)
    return [(u, k, v) for u, v, k in sub.edges(keys=True) if k != E.KNOWS.value]


def pinned_events(events: list[Event], npc: str, n: int = PINNED_PER_NPC) -> list[Event]:
    """Last n events touching the NPC, plus every quest-stage change and reveal."""
    mine = [e for e in events if npc in e.data.values()]
    always = [e for e in events if e.kind in ("advance_quest", "reveal_fact")]
    keep = {e.seq: e for e in mine[-n:] + always}
    return [keep[s] for s in sorted(keep)]


def build_context(g: nx.MultiDiGraph, npc: str, events: list[Event]) -> dict:
    node = g.nodes[npc]
    return {
        "npc": npc,
        "name": node["name"],
        "persona": node.get("persona", ""),
        "location": location_of(g, npc),
        "knowledge": knowledge_view(g, npc),
        "neighbourhood": neighbourhood(g, npc),
        "pinned_events": [e.model_dump() for e in pinned_events(events, npc)],
    }
