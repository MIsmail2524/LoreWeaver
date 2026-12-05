"""World engine: the only writer to the graph (decision D1).

Each operator has STRIPS-style preconditions (``check_*``) and effects
(``_apply``). ``commit`` checks every action first, then applies all of them and
appends one event per action; a proposal is all-or-nothing.
"""
from __future__ import annotations

import copy

import networkx as nx

from .eventlog import EventLog
from .schemas import (AdvanceQuest, ChangeTrust, EdgeType as E, Event, GiveItem,
                      Move, NodeType as N, PickUp, RevealFact, Violation)
from .world import fact_valid, holder_of, location_of, out_targets, trust


def _node_type(g, n):
    return g.nodes[n].get("type") if n in g else None


def check_action(g: nx.MultiDiGraph, a) -> list[Violation]:
    bad = []

    def fail(msg):
        bad.append(Violation(code="illegal_action", detail=f"{a.type}: {msg}"))

    if isinstance(a, Move):
        if _node_type(g, a.actor) not in (N.NPC.value, N.PLAYER.value):
            fail(f"unknown actor {a.actor}")
        elif _node_type(g, a.to) != N.LOCATION.value:
            fail(f"unknown location {a.to}")
    elif isinstance(a, PickUp):
        if _node_type(g, a.item) != N.ITEM.value:
            fail(f"unknown item {a.item}")
        elif a.actor not in g or out_targets(g, a.item, E.LOCATED_IN) != [location_of(g, a.actor)]:
            fail(f"{a.item} is not on the ground where {a.actor} is")
    elif isinstance(a, GiveItem):
        if _node_type(g, a.item) != N.ITEM.value:
            fail(f"unknown item {a.item}")
        elif holder_of(g, a.item) != a.giver:
            fail(f"{a.giver} does not hold {a.item}")
        elif a.receiver not in g or location_of(g, a.giver) != location_of(g, a.receiver):
            fail(f"{a.giver} and {a.receiver} are not in the same place")
    elif isinstance(a, RevealFact):
        if _node_type(g, a.fact) != N.FACT.value:
            fail(f"unknown fact {a.fact}")
        elif a.fact not in out_targets(g, a.speaker, E.KNOWS):
            fail(f"{a.speaker} does not know {a.fact}")
        elif g.nodes[a.fact]["secret"] and trust(g, a.speaker, a.listener) < g.graph["reveal_threshold"]:
            fail(f"trust {a.speaker}->{a.listener} too low to reveal secret {a.fact}")
    elif isinstance(a, AdvanceQuest):
        if _node_type(g, a.quest) != N.QUEST.value:
            fail(f"unknown quest {a.quest}")
        else:
            q = g.nodes[a.quest]
            stages, cur = q["stages"], q["stage"]
            if a.to_stage not in stages or stages.index(a.to_stage) != stages.index(cur) + 1:
                fail(f"{a.quest} cannot go {cur} -> {a.to_stage}")
            for pre in out_targets(g, a.quest, E.PREREQ):
                if g.nodes[pre]["stage"] != g.nodes[pre]["stages"][-1]:
                    fail(f"prerequisite {pre} not done")
            if a.to_stage == stages[-1]:
                for it in out_targets(g, a.quest, E.REQUIRES):
                    if holder_of(g, it) != "player":
                        fail(f"player does not hold required {it}")
    elif isinstance(a, ChangeTrust):
        if _node_type(g, a.source) != N.NPC.value or a.target not in g:
            fail("unknown trust endpoints")
    return bad


def _apply(g: nx.MultiDiGraph, kind: str, d: dict) -> None:
    if kind == "move":
        for loc in out_targets(g, d["actor"], E.AT):
            g.remove_edge(d["actor"], loc, key=E.AT.value)
        g.add_edge(d["actor"], d["to"], key=E.AT.value)
    elif kind == "pick_up":
        loc = out_targets(g, d["item"], E.LOCATED_IN)[0]
        g.remove_edge(d["item"], loc, key=E.LOCATED_IN.value)
        g.add_edge(d["actor"], d["item"], key=E.HOLDS.value)
    elif kind == "give_item":
        g.remove_edge(d["giver"], d["item"], key=E.HOLDS.value)
        g.add_edge(d["receiver"], d["item"], key=E.HOLDS.value)
    elif kind == "reveal_fact":
        if g.get_edge_data(d["listener"], d["fact"], key=E.KNOWS.value) is None:
            g.add_edge(d["listener"], d["fact"], key=E.KNOWS.value)
    elif kind == "gossip":
        if g.get_edge_data(d["listener"], d["fact"], key=E.KNOWS.value) is None:
            g.add_edge(d["listener"], d["fact"], key=E.KNOWS.value)
    elif kind == "advance_quest":
        g.nodes[d["quest"]]["stage"] = d["to_stage"]
    elif kind == "change_trust":
        new = min(1.0, max(0.0, trust(g, d["source"], d["target"]) + d["delta"]))
        g.add_edge(d["source"], d["target"], key=E.TRUSTS.value, value=new)
    else:
        raise ValueError(f"unknown event kind {kind}")


# ---------- reactive rules (P3) ----------
# A committed event can trigger derived events. Derived events are logged like
# any other event (with "cause" = seq of the trigger), so replay applies them
# directly and never re-runs the rules.
TRUST_GIFT = 0.1        # an NPC gives the player an item
TRUST_QUEST_DONE = 0.2  # the player completes an NPC's quest


def gossip_events(graph: nx.MultiDiGraph, mover: str) -> list[tuple[str, dict]]:
    """Lazy gossip: only when an NPC arrives where another NPC is, each tells the
    other the gossip facts it knows and the other does not. Nothing else spreads
    knowledge between NPCs, and secrets are never gossip (checked at load)."""
    derived: list[tuple[str, dict]] = []
    planned: set[tuple[str, str]] = set()
    place: str | None = location_of(graph, mover)
    others: list[str] = sorted(
        npc for npc, data in graph.nodes(data=True)
        if data.get("type") == N.NPC.value and npc != mover and location_of(graph, npc) == place)
    for other in others:
        for speaker, listener in ((mover, other), (other, mover)):
            for fact in sorted(out_targets(graph, speaker, E.KNOWS)):
                if graph.nodes[fact].get("gossip") and fact_valid(graph, fact) \
                        and fact not in out_targets(graph, listener, E.KNOWS) \
                        and (listener, fact) not in planned:
                    planned.add((listener, fact))
                    derived.append(("gossip", {"speaker": speaker, "listener": listener,
                                               "fact": fact}))
    return derived


def reactive_rules(g: nx.MultiDiGraph, kind: str, d: dict) -> list[tuple[str, dict]]:
    derived = []
    if kind == "move" and _node_type(g, d["actor"]) == N.NPC.value:
        derived += gossip_events(g, d["actor"])
    if kind == "give_item" and _node_type(g, d["giver"]) == N.NPC.value \
            and d["receiver"] == "player":
        derived.append(("change_trust", {"source": d["giver"], "target": "player",
                                         "delta": TRUST_GIFT}))
    if kind == "advance_quest":
        q = g.nodes[d["quest"]]
        if d["to_stage"] == q["stages"][-1]:
            for giver in [u for u, _, k in g.in_edges(d["quest"], keys=True)
                          if k == E.GIVES.value]:
                derived.append(("change_trust", {"source": giver, "target": "player",
                                                 "delta": TRUST_QUEST_DONE}))
            # Unlock quests that were waiting on this one.
            for dep in [u for u, _, k in g.in_edges(d["quest"], keys=True)
                        if k == E.PREREQ.value]:
                dq = g.nodes[dep]
                if dq["stage"] == "locked" and dq["stages"][0] == "locked":
                    derived.append(("advance_quest", {"quest": dep, "to_stage": dq["stages"][1]}))
    return derived


class Engine:
    def __init__(self, graph: nx.MultiDiGraph, log: EventLog | None = None):
        self.initial = copy.deepcopy(graph)
        self.g = graph
        self.log = log
        self.seq = 0

    def commit(self, actions: list, turn: int) -> tuple[bool, list[Violation]]:
        # Check against a scratch copy so later actions see earlier effects.
        scratch = copy.deepcopy(self.g)
        problems: list[Violation] = []
        for a in actions:
            v = check_action(scratch, a)
            # Secret reveals use trust from BEFORE this commit, so a proposal
            # cannot raise its own trust (change_trust) and then reveal.
            if isinstance(a, RevealFact) and not v and self.g.nodes.get(a.fact, {}).get("secret") \
                    and trust(self.g, a.speaker, a.listener) < self.g.graph["reveal_threshold"]:
                v = [Violation(code="illegal_action",
                               detail=f"reveal_fact: trust {a.speaker}->{a.listener} too low "
                                      f"(at turn start) to reveal secret {a.fact}")]
            problems += v
            if not v:
                self._apply_with_rules(scratch, a.type, a.model_dump(exclude={"type"}))
        if problems:
            return False, problems
        for a in actions:
            for kind, data in self._apply_with_rules(self.g, a.type,
                                                     a.model_dump(exclude={"type"})):
                self.seq += 1
                if self.log:
                    self.log.append(Event(seq=self.seq, turn=turn, kind=kind, data=data))
        return True, []

    @staticmethod
    def _apply_with_rules(g, kind: str, data: dict) -> list[tuple[str, dict]]:
        """Apply one event and, recursively, the events its rules derive.
        Returns all applied (kind, data) in order, the trigger first."""
        _apply(g, kind, data)
        applied = [(kind, data)]
        for dk, dd in reactive_rules(g, kind, data):
            dd = {**dd, "cause": kind}
            applied += Engine._apply_with_rules(g, dk, dd)
        return applied

    @staticmethod
    def replay(initial: nx.MultiDiGraph, events: list[Event]) -> nx.MultiDiGraph:
        g = copy.deepcopy(initial)
        for ev in events:
            _apply(g, ev.kind, ev.data)
        return g
