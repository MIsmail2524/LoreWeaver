from pathlib import Path

import networkx as nx
import pytest

from loreweaver.context import build_context
from loreweaver.engine import Engine
from loreweaver.eventlog import EventLog
from loreweaver.schemas import (AdvanceQuest, Claim, GiveItem, Move, PickUp, Proposal,
                                RevealFact)
from loreweaver.validator import validate
from loreweaver.world import holder_of, load_world

WORLD = Path(__file__).resolve().parents[1] / "world" / "a3_world.yaml"


@pytest.fixture
def world():
    g, _ = load_world(WORLD)
    return g


def items(g):
    return sorted(n for n, d in g.nodes(data=True) if d["type"] == "item")


def test_world_rules(world):
    secrets = [n for n, d in world.nodes(data=True) if d.get("secret")]
    assert len(secrets) == 3


def test_illegal_give_rejected(world):
    eng = Engine(world)
    ok, v = eng.commit([GiveItem(giver="mara", receiver="player", item="lantern_lens")], turn=1)
    assert not ok and v[0].code == "illegal_action"


def test_item_conservation_and_replay(world, tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    eng = Engine(world, log)
    before = items(world)
    ok, _ = eng.commit([Move(actor="player", to="market"),
                        GiveItem(giver="dace", receiver="player", item="lantern_lens")], turn=1)
    assert ok and holder_of(eng.g, "lantern_lens") == "player"
    assert items(eng.g) == before
    for it in before:  # every item is in exactly one place
        held = [u for u, _, k in eng.g.in_edges(it, keys=True) if k == "holds"]
        placed = [v for _, v, k in eng.g.out_edges(it, keys=True) if k == "located_in"]
        assert len(held) + len(placed) == 1
    rebuilt = Engine.replay(eng.initial, log.read())
    assert nx.utils.graphs_equal(rebuilt, eng.g)


def test_replay_skips_half_written_line(world, tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    eng = Engine(world, log)
    eng.commit([Move(actor="player", to="market")], turn=1)
    with log.path.open("a") as fh:
        fh.write('{"seq": 2, "turn"')
    assert len(log.read()) == 1


def test_quest_prerequisite(world):
    eng = Engine(world)
    ok, v = eng.commit([AdvanceQuest(quest="q2", to_stage="open")], turn=1)
    assert not ok and "prerequisite" in v[0].detail


def test_secret_needs_trust(world):
    eng = Engine(world)
    ok, _ = eng.commit([RevealFact(speaker="dace", listener="player", fact="s3")], turn=1)
    assert not ok


def test_validator_leak_and_contradiction(world):
    p = Proposal(npc="dace", dialogue="That lens? Stolen, and Oswin has the rope.",
                 claims=[Claim(subject="lantern_lens", relation="stolen_from", object="lighthouse"),
                         Claim(subject="rope", relation="held_by", object="oswin")])
    codes = sorted(v.code for v in validate(world, p))
    assert codes == ["contradiction", "leak"]


def test_validator_unknown_fact(world):
    p = Proposal(npc="dace", dialogue="The chart is in the chapel.",
                 claims=[Claim(subject="sea_chart", relation="located_in", object="chapel")])
    assert [v.code for v in validate(world, p)] == ["unknown_fact"]


def test_context_hides_unknown_secrets(world):
    ctx = build_context(world, "mara", [])
    ids = {f["id"] for f in ctx["knowledge"]}
    assert "s1" in ids and "s2" not in ids and "s3" not in ids
    nodes = {x for e in ctx["neighbourhood"] for x in (e[0], e[2])}
    assert not nodes & {"s2", "s3"}


def test_validator_catches_item_location_hallucination(world):
    # p1.1 sample 4: Oswin says the lens is in the lighthouse; Dace holds it at the market.
    p = Proposal(npc="oswin", dialogue="The lens is kept in the lighthouse.",
                 claims=[Claim(subject="lantern_lens", relation="located_in", object="lighthouse")])
    assert [v.code for v in validate(world, p)] == ["contradiction"]
    ok = Proposal(npc="dace", dialogue="My lens is right here in the market.",
                  claims=[Claim(subject="lantern_lens", relation="located_in", object="market")])
    assert validate(world, ok) == []


def test_pick_up(world):
    eng = Engine(world)
    ok, _ = eng.commit([Move(actor="player", to="chapel"),
                        PickUp(actor="player", item="sea_chart")], turn=1)
    assert ok and holder_of(eng.g, "sea_chart") == "player"
    ok, v = eng.commit([PickUp(actor="player", item="rope")], turn=2)  # rope is at harbour
    assert not ok


def test_to_proposal_lenient_reveal():
    from loreweaver.llm import to_proposal
    p, dropped = to_proposal({"dialogue": "hi", "actions": [
        {"type": "reveal_fact", "actor": "dace", "to": "player", "fact": "s3"}],
        "claims": [["a", "b", "c"], ["bad"]]}, "dace")
    assert p.actions[0].speaker == "dace" and p.actions[0].listener == "player"
    assert len(p.claims) == 1 and len(dropped) == 1


def test_recovers_tool_call_wrapped_generation(monkeypatch):
    """Groq 400 tool_use_failed: the proposal arrives wrapped as tool arguments."""
    import httpx
    from groq import BadRequestError
    from loreweaver.llm import LLM

    body = {"error": {"code": "tool_use_failed", "message": "Tool choice is none",
                      "failed_generation": '{"name": "proposal", "arguments": {"npc": "dace",'
                      ' "dialogue": "Sold out.", "actions": [], "claims": []}}'}}
    req = httpx.Request("POST", "https://x")
    err = BadRequestError("bad", response=httpx.Response(400, request=req), body=body)
    llm = LLM.__new__(LLM)
    llm.model, llm.temperature, llm.seed, llm.log_path, llm.reasoning_effort = "m", 0.0, 0, None, None

    calls = []

    def boom(**kw):
        calls.append(kw["seed"])
        llm._last_t0 = 0.0
        raise err
    monkeypatch.setattr(llm, "_create_with_backoff", boom)
    p, rec = llm.propose("sys", [], "dace", "v")
    assert calls == [0, 1, 2]                      # resampled with new seeds
    assert p.dialogue == "Sold out." and rec.parse_error.startswith("tool_use_failed")
    assert rec.schema_failures == 3 and not rec.fallback
