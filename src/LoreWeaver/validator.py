"""Deterministic validator for proposals (decision D8).

Checks typed actions against operator preconditions and claim triples against
the graph and the speaker's knowledge view. Leak: the dialogue asserts a secret
without a legal ``reveal_fact`` action in the same proposal.
"""
from __future__ import annotations

import networkx as nx

from .engine import check_action
from .schemas import Claim, EdgeType as E, Proposal, RevealFact, Violation
from .world import facts, holder_of, location_of, out_targets, resolve_entity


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


# Relations where one subject can have several objects (P3 false-positive
# study: "Dace sells silver coins" was flagged against "Dace sells the lens").
MULTI_VALUED = {"sells", "needed_for"}


def _type(g, n):
    return g.nodes[n].get("type") if n in g else None


def normalize_claim(g: nx.MultiDiGraph, c: Claim) -> Claim:
    """Repair claim-form slips found in the P3 false-positive study, without
    changing what the claim asserts:
    - reversed held_by: (npc, held_by, item) -> (item, held_by, npc)
    - held_by a place:  (item, held_by, location) -> (item, located_in, location)
    - located_in a person: (item, located_in, npc) -> (item, held_by, npc)
    - reversed sells:   (item, sells, npc) -> (npc, sells, item)
    - item "at" a place: (item, at, location) -> (item, located_in, location)
    - names and aliases resolved to ids first ("map" -> sea_chart)
    - (person, holds|has|owns, item) -> (item, held_by, person)"""
    s, r, o = resolve_entity(g, c.subject), c.relation, resolve_entity(g, c.object)
    ts, to = _type(g, s), _type(g, o)
    person = ("npc", "player")
    if r in ("holds", "has", "owns") and ts in person and to == "item":
        # Context lists edges as (npc, holds, item); the model copies that form.
        s, r, o = o, "held_by", s
    elif r == "held_by" and ts in person and to == "item":
        s, o = o, s
    elif r == "held_by" and ts == "item" and to == "location":
        r = "located_in"
    elif r == "located_in" and ts == "item" and to in person:
        r = "held_by"
    elif r == "sells" and ts == "item" and to in person:
        s, o = o, s
    elif r == "at" and ts == "item" and to == "location":
        r = "located_in"
    return Claim(subject=s, relation=r, object=o)


def normalize_claims(g: nx.MultiDiGraph, claims: list[Claim]) -> list[Claim]:
    out, seen = [], set()
    for c in claims:
        n = normalize_claim(g, c)
        if (n.subject, n.relation, n.object) not in seen:
            seen.add((n.subject, n.relation, n.object))
            out.append(n)
    return out


def validate(g: nx.MultiDiGraph, p: Proposal) -> list[Violation]:
    """Check a proposal. Claims are normalized first (idempotent)."""
    out: list[Violation] = []
    p = p.model_copy(update={"claims": normalize_claims(g, p.claims)})
    if p.npc not in g:
        return [Violation(code="unknown_entity", detail=f"npc {p.npc}")]

    for a in p.actions:
        out += check_action(g, a)

    known = set(out_targets(g, p.npc, E.KNOWS))
    # Only a LEGAL reveal licenses stating a secret; an illegal reveal_fact
    # (e.g. trust too low) must not let the secret claim pass the leak check.
    revealed = {a.fact for a in p.actions if isinstance(a, RevealFact) and a.speaker == p.npc
                and not check_action(g, a)}
    index = {(d["subject"], d["relation"], d["object"]): (fid, d) for fid, d in facts(g)}

    for c in p.claims:
        key = (c.subject, c.relation, c.object)
        if c.relation in _FUNCTIONAL and c.subject in g \
                and g.nodes[c.subject].get("type") in ("item", "npc", "player", "quest"):
            truth = _FUNCTIONAL[c.relation](g, c.subject)
            if truth is not None and truth != c.object:
                out.append(Violation(code="contradiction", claim=list(key),
                                     detail=f"{key} but graph says {c.relation}={truth}"))
                continue
            if key not in index:
                continue
            # True, but may still be a fact outside the speaker's knowledge view.
        if key in index:
            fid, d = index[key]
            if fid not in known:
                code = "leak" if d["secret"] else "unknown_fact"
                out.append(Violation(code=code, claim=list(key),
                                     detail=f"{p.npc} does not know {fid}"))
            elif d["secret"] and fid not in revealed:
                out.append(Violation(code="leak", claim=list(key),
                                     detail=f"secret {fid} stated without reveal"))
            continue
        # Same subject + single-valued relation with a different object
        # contradicts a valid fact. Multi-valued relations (Dace can sell
        # several things) never contradict this way.
        if c.relation in MULTI_VALUED:
            continue
        for (s, r, o), (fid, _) in index.items():
            if s == c.subject and r == c.relation and o != c.object:
                out.append(Violation(code="contradiction", claim=list(key),
                                     detail=f"{key} vs fact {fid}"))
    return out
