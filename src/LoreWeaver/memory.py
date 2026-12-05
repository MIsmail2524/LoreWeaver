"""Lossy memory beyond the pinned events (P7): summaries and embedding retrieval.

Modes (the memory ablation of P8):
  graph               nothing extra: knowledge view, 2-hop neighbourhood, pinned events
  summary             plus a short narrative summary per NPC, rewritten every N turns
  embedding           plus the older events most similar to the player's line
  summary+embedding   both

A summary is checked against the event log and the live graph before it is used (the drift
check). A summary with a contradicted or unsupported claim is thrown away and the previous
one stays. The graph and the log stay the only source of truth.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import networkx as nx
import numpy

from .context import pinned_events
from .schemas import Claim, Event, Proposal
from .validator import normalize_claims, validate

MEMORY_MODES: tuple[str, ...] = ("graph", "summary", "embedding", "summary+embedding")
SUMMARY_EVERY_TURNS: int = 6
RETRIEVED_PER_TURN: int = 3
MINILM: str = "sentence-transformers/all-MiniLM-L6-v2"


def event_text(event: Event) -> str:
    """One plain sentence for an event, used for embeddings and for the summariser."""
    details: str = ", ".join(f"{key.replace('_', ' ')} {value}" for key, value in event.data.items()
                             if key != "cause")
    return f"Turn {event.turn}: {event.kind.replace('_', ' ')}: {details}."


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> numpy.ndarray:
        """One unit-length row per text."""
        ...


class HashingEmbedder:
    """Bag of words hashed into a fixed number of slots. A stand-in that needs no download:
    it only matches shared words, so it is a weaker baseline than a real sentence model."""

    def __init__(self, dimensions: int = 256):
        self.dimensions: int = dimensions

    def embed(self, texts: list[str]) -> numpy.ndarray:
        matrix: numpy.ndarray = numpy.zeros((len(texts), self.dimensions))
        for row, text in enumerate(texts):
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                slot: int = int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dimensions
                matrix[row, slot] += 1.0
        norms: numpy.ndarray = numpy.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix / numpy.where(norms == 0, 1.0, norms)


class SentenceTransformerEmbedder:
    """all-MiniLM-L6-v2 through sentence-transformers (`uv sync --extra models`).
    The weights download from Hugging Face on first use."""

    def __init__(self, model_name: str = MINILM):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)

    def embed(self, texts: list[str]) -> numpy.ndarray:
        return numpy.asarray(self.model.encode(texts, normalize_embeddings=True))


@dataclass
class SummaryDraft:
    text: str
    claims: list[Claim]


class Summariser(Protocol):
    def summarise(self, npc_name: str, previous: str, event_lines: list[str]) -> tuple[SummaryDraft, int]:
        """A new summary and the tokens it cost."""
        ...


SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["summary", "claims"],
    "properties": {
        "summary": {"type": "string"},
        "claims": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["subject", "relation", "object"],
            "properties": {"subject": {"type": "string"}, "relation": {"type": "string"},
                           "object": {"type": "string"}}}},
    },
}
SUMMARY_SYSTEM: str = (
    "You keep the memory of a game character. Write at most three sentences, in the first person, "
    "about what happened to you, using ONLY the events listed and the previous summary. Do not add "
    "anything that is not in them. Also list the plain facts your summary states as triples "
    "(subject, relation, object) using the ids that appear in the events. Return JSON.")


class LanguageModelSummariser:
    """Summaries written by the same model that plays the NPCs (any object with complete_json)."""

    def __init__(self, language_model: Any):
        self.language_model: Any = language_model

    def summarise(self, npc_name: str, previous: str, event_lines: list[str]) -> tuple[SummaryDraft, int]:
        user: str = (f"You are {npc_name}.\nPrevious summary: {previous or '(none)'}\nNew events:\n"
                     + "\n".join(f"- {line}" for line in event_lines))
        data, info = self.language_model.complete_json(SUMMARY_SYSTEM, user, SUMMARY_SCHEMA, "memory_summary")
        tokens: int = sum(info.get("tokens", [0, 0]))
        if not data:
            return SummaryDraft(previous, []), tokens
        claims: list[Claim] = [Claim(**claim) for claim in data.get("claims", [])]
        return SummaryDraft(str(data.get("summary", previous)), claims), tokens


@dataclass
class DriftReport:
    contradicted: list[list[str]] = field(default_factory=list)
    unsupported: list[list[str]] = field(default_factory=list)

    @property
    def drifted(self) -> bool:
        return bool(self.contradicted or self.unsupported)


def drift_report(graph: nx.MultiDiGraph, npc: str, covered: list[Event], claims: list[Claim]) -> DriftReport:
    """Check summary claims against the live graph (contradiction, leak, unknown fact) and against
    the events the summary covers (a claim that mentions nothing in them is unsupported)."""
    report: DriftReport = DriftReport()
    mentioned: set[str] = {npc}
    for event in covered:
        mentioned.update(str(value) for value in event.data.values())
    normalised: list[Claim] = normalize_claims(graph, claims)
    for violation in validate(graph, Proposal(npc=npc, dialogue="summary", claims=normalised)):
        if violation.claim:
            report.contradicted.append(violation.claim)
    for claim in normalised:
        if claim.subject not in mentioned and claim.object not in mentioned:
            report.unsupported.append([claim.subject, claim.relation, claim.object])
    return report


class NpcMemory:
    """Extra memory for one episode. Create a new one per episode, so nothing carries over."""

    def __init__(self, mode: str, summariser: Summariser | None = None, embedder: Embedder | None = None,
                 every_turns: int = SUMMARY_EVERY_TURNS, top_k: int = RETRIEVED_PER_TURN):
        if mode not in MEMORY_MODES:
            raise ValueError(f"unknown memory mode {mode}; choose one of {MEMORY_MODES}")
        if "summary" in mode and summariser is None:
            raise ValueError("summary memory needs a summariser")
        if "embedding" in mode and embedder is None:
            raise ValueError("embedding memory needs an embedder")
        self.mode: str = mode
        self.summariser: Summariser | None = summariser
        self.embedder: Embedder | None = embedder
        self.every_turns: int = every_turns
        self.top_k: int = top_k
        self.summaries: dict[str, str] = {}
        self.last_summarised_seq: dict[str, int] = {}
        self.vectors: dict[int, numpy.ndarray] = {}
        self.summary_updates: int = 0
        self.drift_rejections: int = 0
        self.drift_reports: list[dict[str, Any]] = []
        self.last_retrieved: list[int] = []

    def extend_context(self, context: dict, npc: str, player_line: str, events: list[Event]) -> dict:
        extended: dict = dict(context)
        self.last_retrieved = []
        if "summary" in self.mode and self.summaries.get(npc):
            extended["summary"] = self.summaries[npc]
        if "embedding" in self.mode:
            found: list[Event] = self.retrieve(npc, player_line, events)
            self.last_retrieved = [event.seq for event in found]
            if found:
                extended["retrieved_events"] = [event.model_dump() for event in found]
        return extended

    def retrieve(self, npc: str, query: str, events: list[Event]) -> list[Event]:
        """The events touching the NPC that are not pinned already, most similar to the query first."""
        pinned: set[int] = {event.seq for event in pinned_events(events, npc)}
        candidates: list[Event] = [event for event in events
                                   if npc in event.data.values() and event.seq not in pinned]
        if not candidates or self.embedder is None:
            return []
        missing: list[Event] = [event for event in candidates if event.seq not in self.vectors]
        if missing:
            vectors: numpy.ndarray = self.embedder.embed([event_text(event) for event in missing])
            for event, vector in zip(missing, vectors):
                self.vectors[event.seq] = vector
        query_vector: numpy.ndarray = self.embedder.embed([query])[0]
        scored: list[tuple[float, int, Event]] = [
            (float(self.vectors[event.seq] @ query_vector), -event.seq, event) for event in candidates]
        best: list[tuple[float, int, Event]] = sorted(scored, key=lambda item: (item[0], item[1]), reverse=True)
        return sorted((item[2] for item in best[:self.top_k]), key=lambda event: event.seq)

    def after_turn(self, graph: nx.MultiDiGraph, turn: int, events: list[Event]) -> int:
        """Rewrite summaries on every Nth turn. Returns the tokens spent."""
        if "summary" not in self.mode or turn % self.every_turns != 0 or self.summariser is None:
            return 0
        tokens: int = 0
        npcs: list[str] = [name for name, data in graph.nodes(data=True) if data.get("type") == "npc"]
        for npc in npcs:
            fresh: list[Event] = [event for event in events if npc in event.data.values()
                                  and event.seq > self.last_summarised_seq.get(npc, -1)]
            if not fresh:
                continue
            draft, used = self.summariser.summarise(graph.nodes[npc]["name"], self.summaries.get(npc, ""),
                                                    [event_text(event) for event in fresh])
            tokens += used
            report: DriftReport = drift_report(graph, npc, fresh, draft.claims)
            self.last_summarised_seq[npc] = fresh[-1].seq
            if report.drifted:
                self.drift_rejections += 1
                self.drift_reports.append({"turn": turn, "npc": npc, "text": draft.text,
                                           "contradicted": report.contradicted,
                                           "unsupported": report.unsupported})
            else:
                self.summaries[npc] = draft.text
                self.summary_updates += 1
        return tokens

    def turn_info(self) -> dict[str, Any]:
        return {"mode": self.mode, "summary_updates": self.summary_updates,
                "drift_rejections": self.drift_rejections, "retrieved": list(self.last_retrieved)}
