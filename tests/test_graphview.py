"""The world graph view: a fixed layout, so only real changes move nodes."""
from __future__ import annotations

from itertools import combinations
from pathlib import Path

import pytest

from LoreWeaver.graphview import graph_view
from LoreWeaver.schemas import EdgeType as E
from LoreWeaver.world import PLAYER, load_world

ROOT = Path(__file__).resolve().parents[1]
WORLDS = [str(ROOT / "world" / "a3_world.yaml"), str(ROOT / "world" / "a4_world.yaml")]


def positions(view: dict) -> dict[str, tuple[float, float]]:
    return {n["id"]: (n["x"], n["y"]) for n in view["nodes"]}


def move(g, person: str, to: str) -> None:
    for _, target, key in list(g.out_edges(person, keys=True)):
        if key == E.AT.value:
            g.remove_edge(person, target, key=key)
    g.add_edge(person, to, key=E.AT.value)


def hand_over(g, item: str, new_holder: str) -> None:
    for source, _, key in list(g.in_edges(item, keys=True)):
        if key == E.HOLDS.value:
            g.remove_edge(source, item, key=key)
    for _, target, key in list(g.out_edges(item, keys=True)):
        if key == E.LOCATED_IN.value:
            g.remove_edge(item, target, key=key)
    g.add_edge(new_holder, item, key=E.HOLDS.value)


@pytest.mark.parametrize("world", WORLDS)
def test_layout_is_deterministic_and_nodes_do_not_overlap(world: str) -> None:
    g, _ = load_world(world)
    first, second = graph_view(g), graph_view(g)
    assert first == second
    for a, b in combinations(first["nodes"], 2):
        overlap_x = abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2
        overlap_y = abs(a["y"] - b["y"]) < (a["h"] + b["h"]) / 2
        assert not (overlap_x and overlap_y), f"{a['id']} overlaps {b['id']}"
    for n in first["nodes"]:
        assert 0 <= n["x"] - n["w"] / 2 and n["x"] + n["w"] / 2 <= first["width"]
        assert 0 <= n["y"] - n["h"] / 2 and n["y"] + n["h"] / 2 <= first["height_facts"]


@pytest.mark.parametrize("world", WORLDS)
def test_every_edge_has_both_ends_and_trust_carries_a_value(world: str) -> None:
    g, _ = load_world(world)
    view = graph_view(g)
    ids = {n["id"] for n in view["nodes"]}
    kinds = {e["type"] for e in view["edges"]}
    assert {"at", "holds", "located_in", "knows", "trusts", "gives", "requires", "prereq"} <= kinds
    for e in view["edges"]:
        assert e["source"] in ids and e["target"] in ids
        assert ("value" in e) == (e["type"] == "trusts")
        if e["type"] == "trusts":
            assert 0.0 <= e["value"] <= 1.0


def test_only_real_changes_move_nodes() -> None:
    g, _ = load_world(WORLDS[0])
    before = positions(graph_view(g))
    move(g, "mara", "market")                 # a person walks to another location
    hand_over(g, "tide_ledger", PLAYER)       # an item changes hands
    after = positions(graph_view(g))
    assert set(before) == set(after)
    moved = {n for n in before if before[n] != after[n]}
    assert moved == {"mara", "tide_ledger"}


def test_item_stays_beside_its_holder_and_follows_it() -> None:
    g, _ = load_world(WORLDS[0])
    view = positions(graph_view(g))
    lx, ly = view["dace"]
    ix, iy = view["lantern_lens"]
    assert abs(ix - lx) <= 60 and abs(iy - ly) <= 60
    move(g, "dace", "chapel")
    moved = positions(graph_view(g))
    assert moved["lantern_lens"][0] - moved["dace"][0] == ix - lx
    assert moved["lantern_lens"][1] - moved["dace"][1] == iy - ly


def test_people_stand_under_their_location_and_the_player_has_its_own_slot() -> None:
    g, _ = load_world(WORLDS[1])
    for person in [n for n, d in g.nodes(data=True) if d["type"] == "npc"] + [PLAYER]:
        move(g, person, "harbour")            # worst case: everyone in one place
    view = graph_view(g)
    people = [n for n in view["nodes"] if n["type"] in ("npc", "player")]
    assert len(people) == 5
    for a, b in combinations(people, 2):
        assert (a["x"], a["y"]) != (b["x"], b["y"])


def test_facts_follow_quest_state_and_other_facts_keep_their_slot() -> None:
    g, _ = load_world(WORLDS[0])
    before = positions(graph_view(g))
    assert "f1" in before and "f1b" not in before
    g.nodes["q1"]["stage"] = "done"
    after = positions(graph_view(g))
    assert "f1" not in after and "f1b" in after
    for fact in before:
        if fact.startswith("f") and fact not in ("f1",):
            assert before[fact] == after[fact]


def test_quest_nodes_show_their_stage() -> None:
    g, _ = load_world(WORLDS[0])
    g.nodes["q1"]["stage"] = g.nodes["q1"]["stages"][1]
    quest = next(n for n in graph_view(g)["nodes"] if n["id"] == "q1")
    assert quest["stage"] == g.nodes["q1"]["stages"][1] and quest["progress"] == 1


def test_lit_lighthouse_uses_its_own_picture() -> None:
    g, _ = load_world(WORLDS[0])
    view = graph_view(g, lambda loc: "lighthouse_lit" if loc == "lighthouse" else loc)
    node = next(n for n in view["nodes"] if n["id"] == "lighthouse")
    assert node["art"] == "locations/lighthouse_lit.svg"


def test_quest_nodes_list_what_they_need_and_who_gives_them() -> None:
    g, _ = load_world(WORLDS[0])
    quest = next(n for n in graph_view(g)["nodes"] if n["id"] == "q1")
    assert quest["giver"] == "mara" and "lantern_lens" in quest["requires"] and quest["after"] == []
    later = next(n for n in graph_view(g)["nodes"] if n["id"] == "q2")
    assert later["after"] == ["q1"]
