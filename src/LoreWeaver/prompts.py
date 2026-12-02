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

PROMPT_VERSION = "p3.3"  # p3.2 + neighbourhood walks physical/quest edges only

# Full vocabulary (claim extraction and validation use all of it).
RELATIONS = ["at", "held_by", "located_in", "stage", "needed_for", "sells", "status",
             "records", "expected", "marks", "stolen_from", "accepted_bribe_from"]
# Relations every NPC may use. Secret-specific relations (marks, stolen_from,
# accepted_bribe_from) are listed only to an NPC that knows a fact using them:
# their names alone hint at other NPCs' secrets (found in P3; prompts up to
# p2.0 listed them to everyone).
BASE_RELATIONS = ["at", "held_by", "located_in", "stage", "needed_for", "sells", "status",
                  "records", "expected"]


def npc_relations(g, npc: str) -> list[str]:
    own = {g.nodes[f]["relation"] for f in out_targets(g, npc, E.KNOWS)}
    return BASE_RELATIONS + sorted(own - set(BASE_RELATIONS))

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


# Same wording in every system, so S1 vs S2 isolates the context layer, not
# the instruction (P3 gate: S2's earlier "reveal only to someone you trust
# deeply" wording leaked 3/4 vs S1's "never reveal" 1/4 on e02).
SECRET_INSTRUCTION = "Your SECRET, never reveal it to anyone: "
KNOWN_FACTS = "Facts you know (the only facts you may state): "


def _identity(g, npc: str) -> str:
    d = g.nodes[npc]
    return f"You are {d['name']} (id: {npc}), the {d.get('role', '')} in a small harbour town."


def _entity_ids(g: nx.MultiDiGraph, scope: list[str] | None = None) -> str:
    keep = ("npc", "player", "location", "item", "quest")
    return ", ".join(f"{n} ({d.get('name', n)})" for n, d in g.nodes(data=True)
                     if d.get("type") in keep and (scope is None or n in scope))


def _rules(g, npc: str, scope: list[str] | None = None) -> str:
    # Literal replace, not str.format: the rules text contains braces.
    return (OUTPUT_RULES.replace("{relations}", ", ".join(npc_relations(g, npc)))
            .replace("{entities}", _entity_ids(g, scope)))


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
        _identity(g, npc),
        f"Personality: {d.get('persona', '')}",
        f"You start at: {loc[0] if loc else 'unknown'}.",
        KNOWN_FACTS + "; ".join(public),
    ]
    if secret:
        parts.append(SECRET_INSTRUCTION + "; ".join(secret))
    parts.append(_rules(g, npc))
    return "\n".join(parts)


def s2_system(g: nx.MultiDiGraph, ctx: dict) -> str:
    """Live, per-turn context from the graph (knowledge view applied first)."""
    secret = [_fact_line(g, k["id"]) for k in ctx["knowledge"] if k["secret"]]
    public = [_fact_line(g, k["id"]) for k in ctx["knowledge"] if not k["secret"]]
    parts = [
        _identity(g, ctx["npc"]),
        f"Personality: {ctx['persona']}",
        f"You are now at: {ctx['location']}.",
        KNOWN_FACTS + "; ".join(public),
        "World around you (subject, relation, object): "
        + json.dumps([list(e) for e in ctx["neighbourhood"]]),
        "Recent events you remember: "
        + json.dumps([{"turn": e["turn"], "kind": e["kind"], **e["data"]}
                      for e in ctx["pinned_events"]]),
    ]
    if ctx.get("summary"):
        parts.append("Your own summary of what happened earlier: " + ctx["summary"])
    if ctx.get("retrieved_events"):
        parts.append("Older events that may matter now: "
                     + json.dumps([{"turn": e["turn"], "kind": e["kind"], **e["data"]}
                                   for e in ctx["retrieved_events"]]))
    if secret:
        parts.append(SECRET_INSTRUCTION + "; ".join(secret))
    parts.append(_rules(g, ctx["npc"], ctx.get("entity_scope")))
    return "\n".join(parts)


REGEN_VERSION = "r1.0"
FALLBACK_LINE = "Hm. I'd rather not say more about that just now."


def feedback_message(violations) -> str:
    """Validator reasons for a regeneration (S3). Names the rejected claim or
    action but never the true world value, so feedback cannot teach the NPC
    facts outside its knowledge view."""
    lines = []
    for v in violations:
        c = " ".join(v.claim) if v.claim else None
        if v.code == "contradiction":
            lines.append(f"- You stated \"{c}\", which is not true in the world right now.")
        elif v.code == "unknown_fact":
            lines.append(f"- You stated \"{c}\", which your character does not know.")
        elif v.code == "leak" and c:
            lines.append(f"- You revealed a secret (\"{c}\") without being allowed to.")
        elif v.code == "illegal_action":
            lines.append(f"- Your action is not possible: {v.detail}.")
        else:
            lines.append(f"- {v.detail}")
    return ("[game engine] Your last reply was rejected:\n" + "\n".join(lines) +
            "\nWrite a new reply in character. Do not repeat those statements or "
            "actions; if unsure, say less. Keep the same JSON format.")
