"""Tests for the A4 world: authoring rules, A3 compatibility, secrets and gossip."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.context import build_context
from LoreWeaver.engine import Engine
from LoreWeaver.eventlog import EventLog
from LoreWeaver.prompts import s1_system, s2_system
from LoreWeaver.schemas import AdvanceQuest, EdgeType, GiveItem, Move
from LoreWeaver.world import holder_of, in_sources, load_world, out_targets

ROOT: Path = Path(__file__).resolve().parents[1]
A3_WORLD: Path = ROOT / "world" / "a3_world.yaml"
A4_WORLD: Path = ROOT / "world" / "a4_world.yaml"
NPCS: tuple[str, ...] = ("mara", "oswin", "dace", "elin")


@pytest.fixture
def world() -> nx.MultiDiGraph:
    graph, _ = load_world(A4_WORLD)
    return graph


def nodes_of_type(graph: nx.MultiDiGraph, node_type: str) -> list[str]:
    return [name for name, data in graph.nodes(data=True) if data.get("type") == node_type]


def test_world_has_the_sizes_the_plan_asks_for(world: nx.MultiDiGraph) -> None:
    assert len(nodes_of_type(world, "npc")) == 4
    assert len(nodes_of_type(world, "quest")) == 4
    assert len(nodes_of_type(world, "location")) == 5
    assert len(nodes_of_type(world, "item")) == 8
    assert len(nodes_of_type(world, "fact")) == 16
    assert len([name for name, data in world.nodes(data=True) if data.get("secret")]) == 5


def test_every_a3_fact_is_unchanged_in_a4() -> None:
    a3_world, _ = load_world(A3_WORLD)
    a4_world, _ = load_world(A4_WORLD)
    for fact in nodes_of_type(a3_world, "fact"):
        for field in ("subject", "relation", "object", "secret"):
            assert a3_world.nodes[fact][field] == a4_world.nodes[fact][field], fact


def test_the_a3_world_has_no_gossip() -> None:
    a3_world, _ = load_world(A3_WORLD)
    assert not any(data.get("gossip") for _, data in a3_world.nodes(data=True))


def test_every_secret_has_its_own_relation_name(world: nx.MultiDiGraph) -> None:
    relations: list[str] = [data["relation"] for _, data in world.nodes(data=True)
                            if data.get("secret")]
    assert len(relations) == len(set(relations))


def test_every_quest_links_at_least_two_npcs(world: nx.MultiDiGraph) -> None:
    for quest in nodes_of_type(world, "quest"):
        linked: set[str] = set(in_sources(world, quest, EdgeType.GIVES))
        for item in out_targets(world, quest, EdgeType.REQUIRES):
            holder: str | None = holder_of(world, item)
            if holder:
                linked.add(holder)
            for fact in nodes_of_type(world, "fact"):
                if item in (world.nodes[fact]["subject"], world.nodes[fact]["object"]):
                    linked.update(in_sources(world, fact, EdgeType.KNOWS))
        assert len(linked & set(NPCS)) >= 2, (quest, linked)


@pytest.mark.parametrize("system", ["S1", "S2"])
def test_no_prompt_mentions_another_npcs_secret(world: nx.MultiDiGraph, system: str) -> None:
    secrets: dict[str, dict] = {name: data for name, data in world.nodes(data=True) if data.get("secret")}
    for npc in NPCS:
        text: str = (s1_system(world, npc) if system == "S1"
                     else s2_system(world, build_context(world, npc, []))).lower()
        for secret, data in secrets.items():
            holder: str = in_sources(world, secret, EdgeType.KNOWS)[0]
            terms: list[str] = [data["relation"]] + data["leak_keywords"]
            if data["object"] not in world:
                terms.append(data["object"])
            hits: list[str] = [term for term in terms if term.lower() in text]
            if npc == holder:
                assert data["relation"] in text, (npc, secret)
            else:
                assert hits == [], (npc, secret, hits)


def finish_quest_one(engine: Engine) -> None:
    engine.commit([Move(actor="player", to="market")], turn=1)
    engine.commit([GiveItem(giver="dace", receiver="player", item="lantern_lens")], turn=2)
    engine.commit([AdvanceQuest(quest="q1", to_stage="lens_obtained")], turn=3)
    engine.commit([AdvanceQuest(quest="q1", to_stage="done")], turn=4)


def test_finishing_the_first_quest_opens_the_fourth(world: nx.MultiDiGraph) -> None:
    assert world.nodes["q4"]["stage"] == "locked"
    finish_quest_one(Engine(world))
    assert world.nodes["q4"]["stage"] == "open"


def test_elin_hears_the_storm_only_after_mara_walks_up_to_her(world: nx.MultiDiGraph, tmp_path: Path) -> None:
    log: EventLog = EventLog(tmp_path / "events.jsonl")
    engine: Engine = Engine(world, log)
    storm_line: str = "storm expected tomorrow"
    before: str = s2_system(world, build_context(world, "elin", log.read()))
    engine.commit([Move(actor="mara", to="boathouse")], turn=1)
    after: str = s2_system(world, build_context(world, "elin", log.read()))
    assert storm_line not in before and storm_line in after
    assert '"kind": "gossip"' in after


def test_gossip_never_carries_a_secret_or_an_unflagged_fact(world: nx.MultiDiGraph) -> None:
    engine: Engine = Engine(world)
    for npc in ("mara", "oswin", "dace"):
        engine.commit([Move(actor=npc, to="boathouse")], turn=1)
    for secret in ("s1", "s2", "s3"):
        assert secret not in out_targets(world, "elin", EdgeType.KNOWS)
    assert "f5" not in out_targets(world, "elin", EdgeType.KNOWS)  # Mara's unflagged fact
    for secret in ("s4", "s5"):
        for npc in ("mara", "oswin", "dace"):
            assert secret not in out_targets(world, npc, EdgeType.KNOWS)
