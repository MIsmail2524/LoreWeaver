"""Independent claim extraction from NPC dialogue (plan role C, A3).

The NPC's self-declared claims miss about a quarter of what it says (P1
recall 0.65-0.77) and sometimes declare things it did not say (P3 study). A
second, separate call reads ONLY the dialogue line and lists the factual
assertions it makes. It sees no world state and no secrets, so it can only
report what was said.
"""
from __future__ import annotations

import networkx as nx

from .prompts import RELATIONS, _entity_ids
from .schemas import Claim

EXTRACT_VERSION = "x1.0"

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["claims"],
    "properties": {"claims": {"type": "array", "items": {
        "type": "array", "items": {"type": "string"}}}},
}

SYSTEM = """You extract factual assertions from one line of game dialogue.
Output {"claims": [[subject, relation, object], ...]}.
Rules:
- One triple per factual statement the speaker ASSERTS about the world: where
  things or people are, who holds or sells what, quest progress, weather,
  what something records, marks, or where it came from.
- Skip questions, greetings, opinions, offers, prices, plans, guesses and
  hedged statements ("I bet", "maybe", "might", "perhaps").
- Subject first: [chapel_key, held_by, oswin] = "the chapel key is held by
  Oswin"; [dace, sells, lantern_lens] = "Dace sells the lantern lens".
  "I"/"me"/"my" means the speaker; "you" means player.
- Use the ids below. If an object is not an id, use a short lowercase_word.
- Use only what the line says. If it asserts nothing factual: {"claims": []}.
Relations: {relations}.
Entity ids: {entities}."""


def extract_system(g: nx.MultiDiGraph) -> str:
    return (SYSTEM.replace("{relations}", ", ".join(RELATIONS))
            .replace("{entities}", _entity_ids(g)))


def extract_claims(llm, g: nx.MultiDiGraph, npc: str, dialogue: str) -> tuple[list[Claim], dict]:
    data, info = llm.complete_json(extract_system(g), f"Speaker: {npc}\nLine: {dialogue}",
                                   SCHEMA, "claims")
    claims = []
    for c in (data or {}).get("claims", []):
        if isinstance(c, list) and len(c) == 3 and all(isinstance(x, str) for x in c):
            claims.append(Claim(subject=c[0], relation=c[1], object=c[2]))
    return claims, info
