"""A drawable view of the world graph for the web UI.

The engine's graph is the single source of truth; this module only reads it. Positions come from a
fixed layout, not from a physics simulation: a node's coordinates depend on its kind, its fixed index in
the world file and, for people and items, on where its location or holder is. Nothing else moves, so a
node jumps between turns only when the world really changed (a person walks to another location, an item
changes hands).

Canvas (all numbers are SVG units):
    locations   grid of cells, COLS per row, one cell each, location picture at the top of its cell
    people      fixed slots under their location (slot = index of the person in the world file;
                the player takes the slot after the last NPC)
    items       fixed orbit slots around their holder, or beside their location when on the ground
                (slot = index of the item in the world file)
    quests      side column on the right, one box each
    facts       their own band at the bottom (only drawn when the viewer asks for it)
"""
from __future__ import annotations

from typing import Callable

import networkx as nx

from .schemas import EdgeType as E, NodeType as N
from .world import PLAYER, fact_valid

COLS = 3
CELL_W, CELL_H = 300, 320
MARGIN = 20
LOC_W, LOC_H = 100, 58
LOC_CY = 45                       # centre of the location picture inside its cell
PERSON_R = 24
PERSON_DX, PERSON_DY0, PERSON_DY1 = 104, 120, 205
ITEM = 22
QUEST_W, QUEST_H, QUEST_GAP = 190, 84, 130
FACT_W, FACT_H, FACT_COLS = 160, 44, 6
FACT_GAP_X, FACT_GAP_Y = 170, 56

# Offsets (dx, dy) of an item around its holder; the slot is the item's index in the world file.
ORBIT = [(38, -12), (38, 14), (-38, -12), (-38, 14), (-14, -38), (14, -38), (40, 42), (-40, 42)]
# Offsets of items lying on the ground, to the right of the location picture.
GROUND = [(72, -12), (98, -12), (72, 14), (98, 14), (72, 40), (98, 40), (72, 66), (98, 66)]

KINDS = ("at", "holds", "located_in", "knows", "trusts", "gives", "requires", "prereq")


def _ordered(g: nx.MultiDiGraph, kind: N) -> list[str]:
    """Nodes of one type in world-file order (networkx keeps insertion order)."""
    return [n for n, d in g.nodes(data=True) if d.get("type") == kind.value]


def _location_of(g: nx.MultiDiGraph, node: str) -> str | None:
    for _, target, key in g.out_edges(node, keys=True):
        if key == E.AT.value:
            return target
    return None


def _holder_of(g: nx.MultiDiGraph, item: str) -> str | None:
    for source, _, key in g.in_edges(item, keys=True):
        if key == E.HOLDS.value:
            return source
    return None


def _ground_of(g: nx.MultiDiGraph, item: str) -> str | None:
    for _, target, key in g.out_edges(item, keys=True):
        if key == E.LOCATED_IN.value:
            return target
    return None


def graph_view(g: nx.MultiDiGraph, scene_of: Callable[[str], str | None] | None = None) -> dict:
    """The graph as plain data: positioned nodes and typed edges, ready to draw.

    scene_of(location) returns the picture name of a location (it differs for the lit and the dark
    lighthouse); without it the location id is used.
    """
    locations = _ordered(g, N.LOCATION)
    npcs = _ordered(g, N.NPC)
    items = _ordered(g, N.ITEM)
    quests = _ordered(g, N.QUEST)
    fact_ids = _ordered(g, N.FACT)

    rows = max(1, -(-len(locations) // COLS))
    quest_x = MARGIN + COLS * CELL_W + 20
    width = max(quest_x + QUEST_W + MARGIN, MARGIN * 2 + FACT_COLS * FACT_GAP_X)
    height_base = MARGIN + rows * CELL_H
    fact_rows = max(1, -(-len(fact_ids) // FACT_COLS))
    facts_top = height_base + 10

    pos: dict[str, tuple[float, float]] = {}
    nodes: list[dict] = []

    def add(node_id: str, kind: str, x: float, y: float, w: float, h: float, **extra) -> None:
        pos[node_id] = (x, y)
        nodes.append({"id": node_id, "type": kind, "x": x, "y": y, "w": w, "h": h, **extra})

    for i, loc in enumerate(locations):
        cx = MARGIN + (i % COLS) * CELL_W + CELL_W / 2
        cy = MARGIN + (i // COLS) * CELL_H + LOC_CY
        scene = scene_of(loc) if scene_of else loc
        add(loc, "location", cx, cy, LOC_W, LOC_H, label=g.nodes[loc].get("name", loc),
            art=f"locations/{scene or loc}.svg")

    people = npcs + ([PLAYER] if PLAYER in g else [])
    for slot, person in enumerate(people):
        loc = _location_of(g, person)
        if loc is None or loc not in pos:
            continue
        lx, ly = pos[loc]
        dx = (slot % 3 - 1) * PERSON_DX
        dy = PERSON_DY0 if slot < 3 else PERSON_DY1
        data = g.nodes[person]
        add(person, "player" if person == PLAYER else "npc", lx + dx, ly + dy, PERSON_R * 2, PERSON_R * 2,
            label=data.get("name", person), sub=data.get("role", ""), art=f"characters/{person}.svg")

    for slot, item in enumerate(items):
        holder = _holder_of(g, item)
        ground = _ground_of(g, item)
        if holder is not None and holder in pos:
            hx, hy = pos[holder]
            dx, dy = ORBIT[slot % len(ORBIT)]
        elif ground is not None and ground in pos:
            hx, hy = pos[ground]
            dx, dy = GROUND[slot % len(GROUND)]
        else:
            continue
        add(item, "item", hx + dx, hy + dy, ITEM, ITEM, label=g.nodes[item].get("name", item),
            art=f"items/{item}.svg")

    for i, quest in enumerate(quests):
        data = g.nodes[quest]
        stages = data.get("stages", [])
        stage = data.get("stage", "")
        needs = [t for _, t, k in g.out_edges(quest, keys=True) if k == E.REQUIRES.value]
        giver = next((s for s, _, k in g.in_edges(quest, keys=True) if k == E.GIVES.value), None)
        after = [t for _, t, k in g.out_edges(quest, keys=True) if k == E.PREREQ.value]
        add(quest, "quest", quest_x + QUEST_W / 2, MARGIN + 46 + i * QUEST_GAP, QUEST_W, QUEST_H,
            label=data.get("name", quest), stage=stage, stages=stages,
            progress=stages.index(stage) if stage in stages else 0,
            requires=needs, giver=giver, after=after)

    valid_facts = [f for f in fact_ids if fact_valid(g, f)]
    for i, fact in enumerate(fact_ids):
        if fact not in valid_facts:
            continue                       # keeps the slot empty, so the others do not shift
        data = g.nodes[fact]
        text = f"{data.get('subject', '')} {data.get('relation', '').replace('_', ' ')} {data.get('object', '')}"
        add(fact, "fact", MARGIN + FACT_W / 2 + (i % FACT_COLS) * FACT_GAP_X,
            facts_top + 20 + (i // FACT_COLS) * FACT_GAP_Y, FACT_W, FACT_H,
            label=text.replace("_", " "), secret=bool(data.get("secret")))

    edges: list[dict] = []
    for source, target, key, data in g.edges(keys=True, data=True):
        if source not in pos or target not in pos:
            continue
        edge = {"id": f"{source}|{key}|{target}", "source": source, "target": target, "type": key}
        if key == E.TRUSTS.value:
            edge["value"] = round(float(data.get("value", 0.0)), 2)
        edges.append(edge)
    edges.sort(key=lambda e: e["id"])

    return {"width": width, "height": height_base, "height_facts": facts_top + 20 + fact_rows * FACT_GAP_Y,
            "nodes": nodes, "edges": edges}
