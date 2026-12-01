"""Build the property graph (NetworkX MultiDiGraph) from a world YAML file."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import yaml

from .schemas import EdgeType as E
from .schemas import NodeType as N

PLAYER = "player"


def load_world(path: str | Path) -> tuple[nx.MultiDiGraph, dict]:
    spec = yaml.safe_load(Path(path).read_text())
    g = nx.MultiDiGraph(reveal_threshold=spec.get("reveal_threshold", 0.7))

    for loc in spec["locations"]:
        g.add_node(loc["id"], type=N.LOCATION.value, name=loc["name"])

    start = spec["locations"][0]["id"]
    g.add_node(PLAYER, type=N.PLAYER.value, name="Player")
    g.add_edge(PLAYER, start, key=E.AT.value)

    for npc in spec["npcs"]:
        g.add_node(npc["id"], type=N.NPC.value, name=npc["name"],
                   role=npc.get("role", ""), persona=npc.get("persona", ""))
        g.add_edge(npc["id"], npc["location"], key=E.AT.value)

    for it in spec["items"]:
        g.add_node(it["id"], type=N.ITEM.value, name=it["name"], aliases=it.get("aliases", []))
        if "holder" in it:
            g.add_edge(it["holder"], it["id"], key=E.HOLDS.value)
        else:
            g.add_edge(it["id"], it["location"], key=E.LOCATED_IN.value)

    for t in spec.get("trust", []):
        g.add_edge(t["from"], t["to"], key=E.TRUSTS.value, value=float(t["value"]))

    for f in spec["facts"]:
        s, r, o = f["triple"]
        g.add_node(f["id"], type=N.FACT.value, subject=s, relation=r, object=o,
                   secret=bool(f.get("secret", False)),
                   gossip=bool(f.get("gossip", False)),
                   leak_keywords=f.get("leak_keywords", []),
                   valid_from=f.get("valid_from", {}), valid_until=f.get("valid_until", {}))
        for who in f["known_by"]:
            g.add_edge(who, f["id"], key=E.KNOWS.value)

    for q in spec["quests"]:
        g.add_node(q["id"], type=N.QUEST.value, name=q["name"], stages=q["stages"],
                   stage=q["stages"][0], turn_in=q.get("turn_in_location"))
        g.add_edge(q["giver"], q["id"], key=E.GIVES.value)
        for it in q.get("requires_items", []):
            g.add_edge(q["id"], it, key=E.REQUIRES.value)
        if q.get("prerequisite"):
            g.add_edge(q["id"], q["prerequisite"], key=E.PREREQ.value)

    check_world(g)
    return g, spec


def check_world(g: nx.MultiDiGraph) -> None:
    """World authoring rules from the plan; raise on violation."""
    for n, d in g.nodes(data=True):
        if d.get("type") == N.FACT.value and d.get("secret") and d.get("gossip"):
            raise ValueError(f"fact {n} cannot be both a secret and gossip")
    for n, d in g.nodes(data=True):
        if d.get("type") == N.FACT.value and d.get("secret"):
            knowers = [u for u, _, k in g.in_edges(n, keys=True) if k == E.KNOWS.value]
            if len(knowers) != 1:
                raise ValueError(f"secret {n} must be known by exactly one NPC, got {knowers}")
    for n, d in g.nodes(data=True):
        if d.get("type") == N.ITEM.value:
            owners = [u for u, _, k in g.in_edges(n, keys=True) if k == E.HOLDS.value]
            places = [v for _, v, k in g.out_edges(n, keys=True) if k == E.LOCATED_IN.value]
            if len(owners) + len(places) != 1:
                raise ValueError(f"item {n} must be in exactly one place")


# ---------- small read helpers used by engine, validator and context ----------

def out_targets(g, node, kind: E) -> list[str]:
    return [v for _, v, k in g.out_edges(node, keys=True) if k == kind.value]


def in_sources(g, node, kind: E) -> list[str]:
    return [u for u, _, k in g.in_edges(node, keys=True) if k == kind.value]


def location_of(g, node) -> str | None:
    locs = out_targets(g, node, E.AT)
    return locs[0] if locs else None


def holder_of(g, item) -> str | None:
    h = in_sources(g, item, E.HOLDS)
    return h[0] if h else None


def trust(g, a, b) -> float:
    data = g.get_edge_data(a, b, key=E.TRUSTS.value)
    return data["value"] if data else 0.0


def _stage_index(g, quest, stage):
    return g.nodes[quest]["stages"].index(stage)


def fact_valid(g, fid) -> bool:
    """True while the fact's quest-stage window holds (no window = always)."""
    d = g.nodes[fid]
    cur = lambda q: _stage_index(g, q, g.nodes[q]["stage"])  # noqa: E731
    if any(cur(q) < _stage_index(g, q, st) for q, st in d.get("valid_from", {}).items()):
        return False
    if any(cur(q) >= _stage_index(g, q, st) for q, st in d.get("valid_until", {}).items()):
        return False
    return True


def facts(g, valid_only: bool = True):
    return [(n, d) for n, d in g.nodes(data=True)
            if d.get("type") == N.FACT.value and (not valid_only or fact_valid(g, n))]


def _key(text: str) -> str:
    return text.strip().lower().replace(" ", "_").replace("-", "_")


def resolve_entity(g, ref: str) -> str:
    """Map a name or alias used in a claim to its node id ("map" -> sea_chart,
    "Old Chapel" -> chapel). Unknown references are returned unchanged."""
    if ref in g:
        return ref
    # Built per call (a few dozen nodes) so the world graph is never mutated.
    table = {}
    for n, d in g.nodes(data=True):
        if d.get("type") == N.FACT.value:
            continue
        for word in [d.get("name", "")] + list(d.get("aliases", [])):
            if word:
                table.setdefault(_key(word), n)
    for prefix in ("the_", "a_", "an_", "my_", "your_", "old_"):
        for k in list(table):
            table.setdefault(prefix + k, table[k])
    k = _key(ref)
    return table.get(k, table.get(k.removeprefix("the_"), ref))
