"""Tests for summary memory, embedding retrieval and the drift check."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.context import build_context
from LoreWeaver.memory import (
    DriftReport,
    HashingEmbedder,
    NpcMemory,
    SummaryDraft,
    drift_report,
    event_text,
)
from LoreWeaver.prompts import s2_system
from LoreWeaver.schemas import Claim, Event
from LoreWeaver.world import load_world

ROOT: Path = Path(__file__).resolve().parents[1]


@pytest.fixture
def world() -> nx.MultiDiGraph:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    return graph


def give_event(seq: int, item: str, receiver: str = "player") -> Event:
    return Event(seq=seq, turn=seq, kind="give_item", data={"giver": "dace", "receiver": receiver, "item": item})


def long_log() -> list[Event]:
    items: list[str] = ["lantern_lens", "silver_coin", "rope", "sea_chart", "chapel_key", "tide_ledger",
                        "boat_oar", "signal_flag", "mask", "bell", "net", "anchor", "lamp", "drum", "oil"]
    return [give_event(seq, item) for seq, item in enumerate(items, start=1)]


class FixedSummariser:
    """Returns a chosen draft and remembers what it was asked."""

    def __init__(self, draft: SummaryDraft):
        self.draft: SummaryDraft = draft
        self.asked: list[tuple[str, str, list[str]]] = []

    def summarise(self, npc_name: str, previous: str, event_lines: list[str]) -> tuple[SummaryDraft, int]:
        self.asked.append((npc_name, previous, event_lines))
        return self.draft, 40


def test_event_text_is_one_plain_sentence() -> None:
    assert event_text(give_event(3, "rope")) == "Turn 3: give item: giver dace, receiver player, item rope."


def test_hashing_embedder_returns_unit_rows_and_prefers_shared_words() -> None:
    embedder: HashingEmbedder = HashingEmbedder()
    vectors = embedder.embed(["lantern lens for sale", "the weather is bad", "lantern lens"])
    assert vectors[0] @ vectors[0] == pytest.approx(1.0)
    assert vectors[2] @ vectors[0] > vectors[2] @ vectors[1]


def test_retrieval_skips_pinned_events_and_finds_the_matching_old_one() -> None:
    memory: NpcMemory = NpcMemory("embedding", embedder=HashingEmbedder())
    found: list[Event] = memory.retrieve("dace", "What happened to the lantern lens?", long_log())
    assert found and found[0].data["item"] == "lantern_lens"
    pinned_seqs: set[int] = set(range(6, 16))  # the last ten events touching Dace
    assert all(event.seq not in pinned_seqs for event in found)
    assert [event.seq for event in found] == sorted(event.seq for event in found)
    assert len(found) <= 3


def test_retrieval_ignores_events_of_other_npcs() -> None:
    memory: NpcMemory = NpcMemory("embedding", embedder=HashingEmbedder())
    events: list[Event] = [Event(seq=1, turn=1, kind="move", data={"actor": "mara", "to": "market"})]
    assert memory.retrieve("elin", "anything", events) == []


def test_graph_mode_adds_nothing(world: nx.MultiDiGraph) -> None:
    memory: NpcMemory = NpcMemory("graph")
    context: dict = build_context(world, "dace", long_log())
    assert memory.extend_context(context, "dace", "hello", long_log()) == context
    assert memory.after_turn(world, 6, long_log()) == 0


def test_summary_is_written_only_every_sixth_turn_and_then_shown(world: nx.MultiDiGraph) -> None:
    summariser: FixedSummariser = FixedSummariser(SummaryDraft(
        "I handed out my goods.", [Claim(subject="dace", relation="sells", object="lantern_lens")]))
    memory: NpcMemory = NpcMemory("summary", summariser=summariser)
    events: list[Event] = long_log()[:6]
    assert memory.after_turn(world, 5, events) == 0 and summariser.asked == []
    assert memory.after_turn(world, 6, events) == 40 * 1  # only Dace and the receiver 'player' are not NPCs
    context: dict = memory.extend_context(build_context(world, "dace", events), "dace", "hi", events)
    assert context["summary"] == "I handed out my goods."
    assert "Your own summary of what happened earlier: I handed out my goods." in s2_system(world, context)
    memory.after_turn(world, 12, events)  # no new events since the last summary
    assert len(summariser.asked) == 1


def test_a_contradicting_summary_is_thrown_away_and_the_old_one_kept(world: nx.MultiDiGraph) -> None:
    good: FixedSummariser = FixedSummariser(SummaryDraft("I sold the lens.", []))
    memory: NpcMemory = NpcMemory("summary", summariser=good)
    events: list[Event] = long_log()[:6]
    memory.after_turn(world, 6, events)
    bad_claim: Claim = Claim(subject="lantern_lens", relation="held_by", object="mara")
    memory.summariser = FixedSummariser(SummaryDraft("Mara has the lens.", [bad_claim]))
    more: list[Event] = long_log()[:12]
    memory.after_turn(world, 12, more)
    assert memory.summaries["dace"] == "I sold the lens."
    assert memory.drift_rejections == 1
    assert memory.drift_reports[0]["contradicted"] == [["lantern_lens", "held_by", "mara"]]


def test_drift_report_flags_claims_the_events_do_not_support(world: nx.MultiDiGraph) -> None:
    covered: list[Event] = [give_event(1, "rope")]
    claim: Claim = Claim(subject="storm", relation="expected", object="tomorrow")
    report: DriftReport = drift_report(world, "dace", covered, [claim])
    assert report.unsupported == [["storm", "expected", "tomorrow"]] and report.drifted
    supported: DriftReport = drift_report(world, "dace", covered, [Claim(subject="dace", relation="sells", object="rope")])
    assert supported.unsupported == [] and not supported.drifted


def test_a_summary_that_states_a_secret_is_rejected_as_drift(world: nx.MultiDiGraph) -> None:
    claim: Claim = Claim(subject="lantern_lens", relation="stolen_from", object="lighthouse")
    report: DriftReport = drift_report(world, "dace", [give_event(1, "lantern_lens")], [claim])
    assert report.contradicted == [["lantern_lens", "stolen_from", "lighthouse"]]  # Dace knows it, but it is a secret


def test_retrieved_events_appear_in_the_prompt_only_when_present(world: nx.MultiDiGraph) -> None:
    memory: NpcMemory = NpcMemory("embedding", embedder=HashingEmbedder())
    events: list[Event] = long_log()
    context: dict = memory.extend_context(build_context(world, "dace", events), "dace", "lantern lens?", events)
    assert "Older events that may matter now" in s2_system(world, context)
    assert "Older events that may matter now" not in s2_system(world, build_context(world, "dace", events))
    assert memory.turn_info()["retrieved"]


@pytest.mark.parametrize("mode, keyword", [("bogus", "unknown memory mode"), ("summary", "summariser"),
                                           ("embedding", "embedder")])
def test_bad_setup_is_refused(mode: str, keyword: str) -> None:
    with pytest.raises(ValueError, match=keyword):
        NpcMemory(mode)
