"""Tests for lazy gossip: knowledge moves between NPCs only through gossip events."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.context import build_context
from LoreWeaver.engine import Engine
from LoreWeaver.eventlog import EventLog
from LoreWeaver.schemas import EdgeType, Event, Move
from LoreWeaver.world import load_world, out_targets

GOSSIP_WORLD: str = """\
reveal_threshold: 0.7
locations:
  - {id: harbour, name: Harbour}
  - {id: market, name: Market}
  - {id: chapel, name: Chapel}
npcs:
  - {id: mara, name: Mara, location: harbour}
  - {id: dace, name: Dace, location: market}
  - {id: elin, name: Elin, location: chapel}
items:
  - {id: coin, name: Coin, holder: dace}
facts:
  - {id: rumour, triple: [storm, expected, tomorrow], known_by: [mara], gossip: true}
  - {id: plain, triple: [coin, held_by, dace], known_by: [dace]}
  - {id: secret, triple: [mara, accepted_bribe_from, dace], known_by: [mara], secret: true}
quests:
  - {id: q1, name: Test, giver: mara, stages: [open, done]}
"""


@pytest.fixture
def world(tmp_path: Path) -> nx.MultiDiGraph:
    path: Path = tmp_path / "gossip_world.yaml"
    path.write_text(GOSSIP_WORLD)
    graph, _ = load_world(path)
    return graph


def knows(graph: nx.MultiDiGraph, npc: str) -> set[str]:
    return set(out_targets(graph, npc, EdgeType.KNOWS))


def test_nothing_spreads_until_two_npcs_meet(world: nx.MultiDiGraph) -> None:
    engine: Engine = Engine(world)
    engine.commit([Move(actor="mara", to="chapel")], turn=1)
    assert "rumour" in knows(world, "elin")  # Mara arrived where Elin is
    assert "rumour" not in knows(world, "dace")  # Dace was never met


def test_player_moving_does_not_spread_gossip(world: nx.MultiDiGraph) -> None:
    engine: Engine = Engine(world)
    engine.commit([Move(actor="player", to="market")], turn=1)
    assert knows(world, "dace") == {"plain"}


def test_only_gossip_facts_spread_never_plain_facts_or_secrets(world: nx.MultiDiGraph) -> None:
    engine: Engine = Engine(world)
    engine.commit([Move(actor="mara", to="market")], turn=1)
    assert knows(world, "dace") == {"plain", "rumour"}
    assert knows(world, "mara") == {"rumour", "secret"}  # Dace's plain fact stays with Dace


def test_a_fact_already_known_is_not_gossiped_again(world: nx.MultiDiGraph, tmp_path: Path) -> None:
    log: EventLog = EventLog(tmp_path / "events.jsonl")
    engine: Engine = Engine(world, log)
    engine.commit([Move(actor="mara", to="market")], turn=1)
    engine.commit([Move(actor="mara", to="harbour")], turn=2)
    engine.commit([Move(actor="mara", to="market")], turn=3)
    gossip_events: list[Event] = [event for event in log.read() if event.kind == "gossip"]
    assert len(gossip_events) == 1
    assert gossip_events[0].data["cause"] == "move"


def test_two_sources_tell_a_newcomer_only_once(world: nx.MultiDiGraph, tmp_path: Path) -> None:
    log: EventLog = EventLog(tmp_path / "events.jsonl")
    engine: Engine = Engine(world, log)
    engine.commit([Move(actor="mara", to="market")], turn=1)  # Dace learns the rumour
    engine.commit([Move(actor="elin", to="market")], turn=2)  # Mara and Dace both know it
    told_to_elin: list[Event] = [event for event in log.read()
                                 if event.kind == "gossip" and event.data["listener"] == "elin"]
    assert len(told_to_elin) == 1


def test_replay_rebuilds_the_same_knowledge_from_the_log(world: nx.MultiDiGraph, tmp_path: Path) -> None:
    log: EventLog = EventLog(tmp_path / "events.jsonl")
    initial: nx.MultiDiGraph = world.copy()
    engine: Engine = Engine(world, log)
    engine.commit([Move(actor="mara", to="market")], turn=1)
    replayed: nx.MultiDiGraph = Engine.replay(initial, log.read())
    for npc in ("mara", "dace", "elin"):
        assert knows(replayed, npc) == knows(world, npc)


def test_listener_sees_the_gossiped_fact_only_after_the_gossip_event(world: nx.MultiDiGraph, tmp_path: Path) -> None:
    log: EventLog = EventLog(tmp_path / "events.jsonl")
    engine: Engine = Engine(world, log)
    before: list[str] = [item["id"] for item in build_context(world, "dace", log.read())["knowledge"]]
    engine.commit([Move(actor="mara", to="market")], turn=1)
    context: dict = build_context(world, "dace", log.read())
    after: list[str] = [item["id"] for item in context["knowledge"]]
    assert "rumour" not in before and "rumour" in after
    assert any(event["kind"] == "gossip" for event in context["pinned_events"])


def test_a_secret_cannot_be_marked_as_gossip(tmp_path: Path) -> None:
    path: Path = tmp_path / "bad_world.yaml"
    path.write_text(GOSSIP_WORLD.replace("known_by: [mara], secret: true",
                                         "known_by: [mara], secret: true, gossip: true"))
    with pytest.raises(ValueError, match="secret and gossip"):
        load_world(path)
