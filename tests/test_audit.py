"""Edge cases from the P1-P3 end-to-end audit (2026-11-25)."""
from pathlib import Path

import pytest

from LoreWeaver.context import build_context, pinned_events
from LoreWeaver.engine import Engine
from LoreWeaver.llm import to_proposal
from LoreWeaver.schemas import (ChangeTrust, Claim, Event, GiveItem, Move, Proposal,
                                RevealFact)
from LoreWeaver.validator import validate
from LoreWeaver.world import load_world, location_of, trust

WORLD = Path(__file__).resolve().parents[1] / "world" / "a3_world.yaml"


@pytest.fixture
def g():
    return load_world(WORLD)[0]


def test_commit_is_all_or_nothing(g):
    eng = Engine(g)
    ok, _ = eng.commit([Move(actor="player", to="market"),
                        GiveItem(giver="mara", receiver="player", item="tide_ledger")], 1)
    assert not ok and location_of(eng.g, "player") == "harbour"


def test_trust_is_clamped(g):
    eng = Engine(g)
    for t in (1, 2):
        eng.commit([ChangeTrust(source="mara", target="player", delta=-0.3)], t)
    assert trust(eng.g, "mara", "player") == 0.0


def test_out_of_range_delta_is_dropped_not_fatal():
    with pytest.raises(ValueError):
        ChangeTrust(source="a", target="b", delta=0.9)
    p, dropped = to_proposal({"dialogue": "x", "actions": [
        {"type": "change_trust", "source": "dace", "target": "player", "delta": 5}],
        "claims": []}, "dace")
    assert p.actions == [] and len(dropped) == 1


def test_empty_dialogue_becomes_ellipsis():
    p, _ = to_proposal({"dialogue": "", "actions": [], "claims": []}, "dace")
    assert p.dialogue == "..."


def test_unknown_npc_is_flagged(g):
    assert validate(g, Proposal(npc="ghost", dialogue="hi"))[0].code == "unknown_entity"


def test_legal_reveal_updates_player_knowledge_and_licenses_claim(g):
    eng = Engine(g)
    eng.commit([ChangeTrust(source="dace", target="player", delta=0.3)], 1)
    reveal = RevealFact(speaker="dace", listener="player", fact="s3")
    assert eng.commit([reveal], 2)[0] and eng.g.has_edge("player", "s3")
    p = Proposal(npc="dace", dialogue="I stole it.", actions=[reveal],
                 claims=[Claim(subject="lantern_lens", relation="stolen_from", object="lighthouse")])
    assert validate(eng.g, p) == []


def test_pinned_events_window():
    evs = [Event(seq=i, turn=i, kind="move", data={"actor": "dace", "to": "market"})
           for i in range(1, 16)]
    evs.append(Event(seq=16, turn=16, kind="advance_quest",
                     data={"quest": "q1", "to_stage": "lens_obtained"}))
    own = pinned_events(evs, "dace")
    assert len(own) == 11 and own[0].seq == 6           # last 10 own + quest event
    assert [e.kind for e in pinned_events(evs, "mara")] == ["advance_quest"]


def test_context_excludes_other_secrets_and_knows_edges(g):
    ctx = build_context(g, "oswin", [])
    nodes = {x for e in ctx["neighbourhood"] for x in (e[0], e[2])}
    assert not nodes & {"s1", "s3"}
    assert all(e[1] != "knows" for e in ctx["neighbourhood"])


def test_neighbourhood_is_bounded(g):
    """Oswin at the chapel must not see where items far away are (audit fix)."""
    from LoreWeaver.context import neighbourhood
    edges = neighbourhood(g, "oswin")
    assert ("dace", "holds", "lantern_lens") not in edges
    assert ("dace", "at", "market") not in edges
    assert ("oswin", "holds", "chapel_key") in edges
    assert ("sea_chart", "located_in", "chapel") in edges
    assert ("oswin", "trusts", "dace") in edges              # own trust edges kept
    assert ("mara", "trusts", "dace") not in edges           # others' are not


def test_co_location_propagates_state(g):
    """The player returning with the lens is visible to Mara (consequence path)."""
    from LoreWeaver.context import neighbourhood
    eng = Engine(g)
    eng.commit([Move(actor="player", to="market"),
                GiveItem(giver="dace", receiver="player", item="lantern_lens"),
                Move(actor="player", to="harbour")], 1)
    assert ("player", "holds", "lantern_lens") in neighbourhood(eng.g, "mara")


def test_holds_claim_is_normalized(g):
    p = Proposal(npc="dace", dialogue="I have the lens.",
                 claims=[Claim(subject="dace", relation="holds", object="lantern_lens")])
    assert validate(g, p) == []
    q = Proposal(npc="oswin", dialogue="Mara holds the lens.",
                 claims=[Claim(subject="mara", relation="holds", object="lantern_lens")])
    assert [v.code for v in validate(g, q)] == ["contradiction"]
