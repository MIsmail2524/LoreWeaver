"""Frozen schemas: graph node/edge types, NPC proposals and committed events.

The LLM only ever produces a ``Proposal``. The engine validates it and, if
accepted, turns it into ``Event`` records; events are the only write path.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


class NodeType(str, Enum):
    NPC = "npc"
    PLAYER = "player"
    LOCATION = "location"
    ITEM = "item"
    QUEST = "quest"
    FACT = "fact"


class EdgeType(str, Enum):
    AT = "at"                # npc/player -> location
    HOLDS = "holds"          # npc/player -> item
    LOCATED_IN = "located_in"  # item -> location (item on the ground)
    KNOWS = "knows"          # npc/player -> fact
    GIVES = "gives"          # npc -> quest
    REQUIRES = "requires"    # quest -> item
    PREREQ = "prereq"        # quest -> quest
    TRUSTS = "trusts"        # npc -> npc/player, attr value in [0, 1]


# ---------- actions the model may propose ----------

class Move(BaseModel):
    type: Literal["move"] = "move"
    actor: str
    to: str


class PickUp(BaseModel):
    type: Literal["pick_up"] = "pick_up"
    actor: str
    item: str


class GiveItem(BaseModel):
    type: Literal["give_item"] = "give_item"
    giver: str
    receiver: str
    item: str


class RevealFact(BaseModel):
    type: Literal["reveal_fact"] = "reveal_fact"
    speaker: str
    listener: str
    fact: str


class AdvanceQuest(BaseModel):
    type: Literal["advance_quest"] = "advance_quest"
    quest: str
    to_stage: str


class ChangeTrust(BaseModel):
    type: Literal["change_trust"] = "change_trust"
    source: str
    target: str
    delta: float = Field(ge=-0.3, le=0.3)


Action = Annotated[
    Union[Move, PickUp, GiveItem, RevealFact, AdvanceQuest, ChangeTrust],
    Field(discriminator="type"),
]


class Claim(BaseModel):
    """A factual assertion made in the dialogue line, as a triple."""
    subject: str
    relation: str
    object: str


class Proposal(BaseModel):
    """What the NPC model returns for one turn (constrained-decoding target)."""
    npc: str
    dialogue: str = Field(min_length=1, max_length=600)
    actions: list[Action] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)


class Event(BaseModel):
    """One committed world change. Appended to the JSONL log."""
    seq: int
    turn: int
    kind: str
    data: dict
    schema_version: str = SCHEMA_VERSION


class Violation(BaseModel):
    code: Literal["illegal_action", "contradiction", "leak", "unknown_fact", "unknown_entity"]
    detail: str
    # The offending claim triple, when the violation comes from a claim. Used
    # to tell the model what to drop without revealing the true world state.
    claim: list[str] | None = None
