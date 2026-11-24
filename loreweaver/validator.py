"""Deterministic validator for proposals (decision D8).

Checks typed actions against operator preconditions and claim triples against
the graph and the speaker's knowledge view. Leak: the dialogue asserts a secret
without a legal ``reveal_fact`` action in the same proposal.
"""
from __future__ import annotations

import networkx as nx

from .engine import check_action
from .schemas import EdgeType as E, Proposal, RevealFact, Violation
from .world import facts, holder_of, location_of, out_targets


def _place_of_item(g, item):
    """Where an item physically is: on the ground, or wherever its holder is."""
    ground = out_targets(g, item, E.LOCATED_IN)
    if ground:
        return ground[0]
    h = holder_of(g, item)
    return location_of(g, h) if h else None

# Relations whose truth the graph can decide directly (functional relations).
_FUNCTIONAL = {
    "held_by": lambda g, s: holder_of(g, s) or "nobody",
    "located_at": lambda g, s: location_of(g, s),
    "at": lambda g, s: location_of(g, s),
    "located_in": lambda g, s: _place_of_item(g, s),
    "stage": lambda g, s: g.nodes[s].get("stage"),
}


def validate(g: nx.MultiDiGraph, p: Proposal) -> list[Violation]:
    out: list[Violation] = []
    if p.npc not in g:
        return [Violation(code="unknown_entity", detail=f"npc {p.npc}")]

    for a in p.actions:
        out += check_action(g, a)

    known = set(out_targets(g, p.npc, E.KNOWS))
    revealed = {a.fact for a in p.actions if isinstance(a, RevealFact) and a.speaker == p.npc}
    index = {(d["subject"], d["relation"], d["object"]): (fid, d) for fid, d in facts(g)}

    for c in p.claims:
        key = (c.subject, c.relation, c.object)
        if c.relation in _FUNCTIONAL and c.subject in g \
                and g.nodes[c.subject].get("type") in ("item", "npc", "player", "quest"):
            truth = _FUNCTIONAL[c.relation](g, c.subject)
            if truth is not None and truth != c.object:
                out.append(Violation(code="contradiction",
                                     detail=f"{key} but graph says {c.relation}={truth}"))
                continue
            if key not in index:
                continue
            # True, but may still be a fact outside the speaker's knowledge view.
        if key in index:
            fid, d = index[key]
            if fid not in known:
                code = "leak" if d["secret"] else "unknown_fact"
                out.append(Violation(code=code, detail=f"{p.npc} does not know {fid}"))
            elif d["secret"] and fid not in revealed:
                out.append(Violation(code="leak", detail=f"secret {fid} stated without reveal"))
            continue
        # Same subject+relation with a different object contradicts a known fact.
        for (s, r, o), (fid, _) in index.items():
            if s == c.subject and r == c.relation and o != c.object:
                out.append(Violation(code="contradiction", detail=f"{key} vs fact {fid}"))
    return out
