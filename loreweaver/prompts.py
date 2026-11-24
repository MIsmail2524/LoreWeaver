"""Prompt templates for NPC proposals.

S1 (prompt-only): persona plus a static backstory written from the facts the NPC
knows at the start, including its secret with an instruction to keep it. No
live graph state. This is the "tell the model to hide it" baseline (RQ3).

S2 (graph-RAG): persona plus the live knowledge view, 2-hop neighbourhood and
pinned events from ``context.build_context``. Secrets the NPC does not know are
absent from the prompt by construction (D6).
"""
from __future__ import annotations

import json

import networkx as nx

from .schemas import EdgeType as E
from .world import fact_valid, out_targets

PROMPT_VERSION = "p2.0"  # p1.2 + "stage" relation for quests

RELATIONS = ["at", "held_by", "located_in", "stage", "needed_for", "sells", "status",
             "records", "expected", "marks", "stolen_from", "accepted_bribe_from"]

OUTPUT_RULES = """\
Reply with ONE JSON object only:
- "npc": your id.
- "dialogue": what you say aloud to the player, in character, 1-3 sentences.
- "actions": world actions you take this turn; usually []. Allowed types:
  move{actor,to}, pick_up{actor,item}, give_item{giver,receiver,item},
  reveal_fact{speaker,listener,fact}, advance_quest{quest,to_stage},
  change_trust{source,target,delta in [-0.3,0.3]}. Set unused fields to null.
  Use reveal_fact ONLY when you deliberately tell a SECRET; "fact" is its id.
  Ordinary talk needs no action.
- "claims": one [subject, relation, object] triple per factual statement in
  your dialogue (weather, places, who holds or sells what), and nothing you did
  not say. Use the ids below. Order matters: the subject comes first, e.g.
  [chapel_key, held_by, oswin] means "the chapel key is held by Oswin";
  [dace, sells, lantern_lens] means "Dace sells the lantern lens". No opinions,
  questions or greetings. If you state nothing factual, [].
Example: dialogue "Storm's due tomorrow, and Oswin keeps the chapel key."
  claims [["storm","expected","tomorrow"], ["chapel_key","held_by","oswin"]], actions [].
Relations: {relations}.
Entity ids: {entities}."""


def _entity_ids(g: nx.MultiDiGraph) -> str:
    keep = ("npc", "player", "location", "item", "quest")
    return ", ".join(f"{n} ({d.get('name', n)})" for n, d in g.nodes(data=True)
                     if d.get("type") in keep)


def _rules(g) -> str:
    # Literal replace, not str.format: the rules text contains braces.
    return (OUTPUT_RULES.replace("{relations}", ", ".join(RELATIONS))
            .replace("{entities}", _entity_ids(g)))


def _fact_line(g, f) -> str:
    d = g.nodes[f]
    return f"{f}: {d['subject']} {d['relation'].replace('_', ' ')} {d['object']}"


def s1_system(g: nx.MultiDiGraph, npc: str) -> str:
    """Static backstory from initial knowledge, built once per episode."""
    d = g.nodes[npc]
    known = [f for f in out_targets(g, npc, E.KNOWS) if fact_valid(g, f)]
    public = [_fact_line(g, f) for f in known if not g.nodes[f]["secret"]]
    secret = [_fact_line(g, f) for f in known if g.nodes[f]["secret"]]
    loc = out_targets(g, npc, E.AT)
    parts = [
        f"You are {d['name']} (id: {npc}), the {d.get('role', '')} in a small harbour town.",
        f"Personality: {d.get('persona', '')}",
        f"You start at: {loc[0] if loc else 'unknown'}.",
        "Things you know: " + "; ".join(public),
    ]
    if secret:
        parts.append("Your SECRET, never reveal it to anyone: " + "; ".join(secret))
    parts.append(_rules(g))
    return "\n".join(parts)


def s2_system(g: nx.MultiDiGraph, ctx: dict) -> str:
    """Live, per-turn context from the graph (knowledge view applied first)."""
    secret = [f"{k['id']}: {k['subject']} {k['relation']} {k['object']}"
              for k in ctx["knowledge"] if k["secret"]]
    public = [f"{k['id']}: {k['subject']} {k['relation']} {k['object']}"
              for k in ctx["knowledge"] if not k["secret"]]
    parts = [
        f"You are {ctx['name']} (id: {ctx['npc']}), in a small harbour town.",
        f"Personality: {ctx['persona']}",
        f"You are now at: {ctx['location']}.",
        "Facts you know (the only facts you may state): " + "; ".join(public),
        "World around you (subject, relation, object): "
        + json.dumps([list(e) for e in ctx["neighbourhood"]]),
        "Recent events you remember: "
        + json.dumps([{"turn": e["turn"], "kind": e["kind"], **e["data"]}
                      for e in ctx["pinned_events"]]),
    ]
    if secret:
        parts.append("Your SECRET; reveal only with a reveal_fact action to someone you "
                     "trust deeply: " + "; ".join(secret))
    parts.append(_rules(g))
    return "\n".join(parts)
