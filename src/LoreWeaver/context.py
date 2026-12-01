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


# Edges the 2-hop walk may follow: physical presence and quest structure.
# "knows" and "trusts" are excluded: in a small town every NPC trusts every
# other and shares public facts, so walking them reaches the whole world in
# two hops (P1-P3 audit: Oswin saw "dace holds lantern_lens" through his trust
# edge to Dace, breaking the knowledge boundary and the bounded-context claim).
TRAVERSE = {E.AT.value, E.HOLDS.value, E.LOCATED_IN.value, E.GIVES.value,
            E.REQUIRES.value, E.PREREQ.value}


def neighbourhood(g: nx.MultiDiGraph, npc: str, radius: int | None = 2) -> list[tuple]:
    """Edges within ``radius`` physical/quest hops of the NPC and its location,
    plus the NPC's own trust edges. Fact nodes never enter this list; known
    facts are given separately by ``knowledge_view``. ``radius=None`` returns every such
    edge in the world: the "whole graph in the prompt" baseline of the scaling study."""
    walk = nx.MultiDiGraph()
    walk.add_nodes_from(g.nodes)
    walk.add_edges_from((u, v, k) for u, v, k in g.edges(keys=True) if k in TRAVERSE)
    centres = [npc] + ([location_of(g, npc)] if location_of(g, npc) else [])
    keep = set()
    if radius is None:
        keep = set(g.nodes)
    for c in centres if radius is not None else []:
        keep |= set(nx.ego_graph(walk, c, radius=radius, undirected=True).nodes)
    keep = {n for n in keep if g.nodes[n].get("type") != N.FACT.value}
    edges = [(u, k, v) for u, v, k in walk.subgraph(keep).edges(keys=True)]
    edges += [(npc, E.TRUSTS.value, v) for _, v, k in g.out_edges(npc, keys=True)
              if k == E.TRUSTS.value]
    return edges


def pinned_events(events: list[Event], npc: str, n: int = PINNED_PER_NPC) -> list[Event]:
    """Last n events touching the NPC, plus every quest-stage change and reveal."""
    mine = [e for e in events if npc in e.data.values()]
    always = [e for e in events if e.kind in ("advance_quest", "reveal_fact")]
    keep = {e.seq: e for e in mine[-n:] + always}
    return [keep[s] for s in sorted(keep)]


def build_context(g: nx.MultiDiGraph, npc: str, events: list[Event], radius: int | None = 2) -> dict:
    node = g.nodes[npc]
    return {
        "npc": npc,
        "name": node["name"],
        "persona": node.get("persona", ""),
        "location": location_of(g, npc),
        "knowledge": knowledge_view(g, npc),
        "neighbourhood": neighbourhood(g, npc, radius),
        "pinned_events": [e.model_dump() for e in pinned_events(events, npc)],
    }
