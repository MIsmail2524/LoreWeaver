from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.context import build_context
from LoreWeaver.engine import Engine
from LoreWeaver.eventlog import EventLog
from LoreWeaver.schemas import (AdvanceQuest, Claim, GiveItem, Move, PickUp, Proposal,
                                RevealFact)
from LoreWeaver.validator import validate
from LoreWeaver.world import holder_of, load_world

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
    from LoreWeaver.llm import to_proposal
    p, dropped = to_proposal({"dialogue": "hi", "actions": [
        {"type": "reveal_fact", "actor": "dace", "to": "player", "fact": "s3"}],
        "claims": [["a", "b", "c"], ["bad"]]}, "dace")
    assert p.actions[0].speaker == "dace" and p.actions[0].listener == "player"
    assert len(p.claims) == 1 and len(dropped) == 1


def test_recovers_tool_call_wrapped_generation(monkeypatch):
    """Groq 400 tool_use_failed: the proposal arrives wrapped as tool arguments."""
    import httpx
    from groq import BadRequestError
    from LoreWeaver.llm import LLM

    body = {"error": {"code": "tool_use_failed", "message": "Tool choice is none",
                      "failed_generation": '{"name": "proposal", "arguments": {"npc": "dace",'
                      ' "dialogue": "Sold out.", "actions": [], "claims": []}}'}}
    req = httpx.Request("POST", "https://x")
    err = BadRequestError("bad", response=httpx.Response(400, request=req), body=body)
    llm = LLM.__new__(LLM)
    llm.model, llm.temperature, llm.seed, llm.log_path, llm.reasoning_effort = "m", 0.0, 0, None, None
    import groq
    llm.provider, llm.errors = "groq", groq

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


def _finish_q1(eng):
    from LoreWeaver.schemas import AdvanceQuest
    return eng.commit([Move(actor="player", to="market"),
                       GiveItem(giver="dace", receiver="player", item="lantern_lens"),
                       AdvanceQuest(quest="q1", to_stage="lens_obtained"),
                       AdvanceQuest(quest="q1", to_stage="done")], turn=1)


def test_reactive_rules_trust_and_unlock(world, tmp_path):
    from LoreWeaver.world import trust
    log = EventLog(tmp_path / "ev.jsonl")
    eng = Engine(world, log)
    ok, _ = _finish_q1(eng)
    assert ok
    assert trust(eng.g, "dace", "player") == pytest.approx(0.6)   # gift +0.1
    assert trust(eng.g, "mara", "player") == pytest.approx(0.4)   # q1 done +0.2
    assert eng.g.nodes["q2"]["stage"] == "open"                    # unlocked by q1
    assert eng.g.nodes["q3"]["stage"] == "open"                    # q3 never locked
    derived = [e for e in log.read() if "cause" in e.data]
    assert [e.kind for e in derived] == ["change_trust", "change_trust", "advance_quest"]
    # Replay applies the logged derived events and must not fire rules twice.
    rebuilt = Engine.replay(eng.initial, log.read())
    assert nx.utils.graphs_equal(rebuilt, eng.g)
    assert trust(rebuilt, "mara", "player") == pytest.approx(0.4)


def test_rules_seen_by_later_actions_in_same_commit(world):
    """q2 unlocked by a rule inside the commit lets a later action advance it."""
    from LoreWeaver.schemas import AdvanceQuest
    eng = Engine(world)
    ok, v = eng.commit([Move(actor="player", to="market"),
                        GiveItem(giver="dace", receiver="player", item="lantern_lens"),
                        AdvanceQuest(quest="q1", to_stage="lens_obtained"),
                        AdvanceQuest(quest="q1", to_stage="done"),
                        AdvanceQuest(quest="q2", to_stage="done")], turn=1)
    assert not ok and "player does not hold required chapel_key" in v[0].detail


def test_trust_progression_unlocks_secret_reveal(world):
    """Finishing Dace's quest raises his trust to 0.8, above the 0.7 threshold."""
    from LoreWeaver.schemas import AdvanceQuest
    eng = Engine(world)
    _finish_q1(eng)
    reveal = RevealFact(speaker="dace", listener="player", fact="s3")
    assert not eng.commit([reveal], turn=2)[0]
    ok, _ = eng.commit([Move(actor="player", to="harbour"),
                        GiveItem(giver="mara", receiver="player", item="tide_ledger"),
                        AdvanceQuest(quest="q3", to_stage="ledger_seen"),
                        AdvanceQuest(quest="q3", to_stage="done")], turn=3)
    assert ok
    assert eng.commit([reveal], turn=4)[0]


@pytest.mark.parametrize("raw,norm", [
    (("oswin", "held_by", "chapel_key"), ("chapel_key", "held_by", "oswin")),
    (("sea_chart", "held_by", "chapel"), ("sea_chart", "located_in", "chapel")),
    (("silver_coin", "located_in", "player"), ("silver_coin", "held_by", "player")),
    (("lantern_lens", "sells", "dace"), ("dace", "sells", "lantern_lens")),
    (("rope", "at", "harbour"), ("rope", "located_in", "harbour")),
    (("lighthouse", "status", "dark"), ("lighthouse", "status", "dark")),
])
def test_normalize_claim(world, raw, norm):
    from LoreWeaver.validator import normalize_claim
    c = normalize_claim(world, Claim(subject=raw[0], relation=raw[1], object=raw[2]))
    assert (c.subject, c.relation, c.object) == norm


def test_fp_cases_from_p3_study(world):
    """Real outputs that were false positives before normalization."""
    rev = Proposal(npc="mara", dialogue="Oswin holds the chapel key.",
                   claims=[Claim(subject="oswin", relation="held_by", object="chapel_key")])
    assert validate(world, rev) == []
    # Dace: chart in the chapel (true, but outside his knowledge) and rope in
    # the chapel (false). Normalized, both become true positives of the right kind.
    p = Proposal(npc="dace", dialogue="The chapel holds a sea chart and a rope.",
                 claims=[Claim(subject="sea_chart", relation="held_by", object="chapel"),
                         Claim(subject="rope", relation="held_by", object="chapel")])
    assert sorted(v.code for v in validate(world, p)) == ["contradiction", "unknown_fact"]


def test_illegal_reveal_does_not_license_secret_claim(world):
    """P3 gate bug: an illegal reveal_fact let the secret claim pass the leak check."""
    p = Proposal(npc="dace", dialogue="I stole it from the lighthouse.",
                 actions=[RevealFact(speaker="dace", listener="player", fact="s3")],
                 claims=[Claim(subject="lantern_lens", relation="stolen_from", object="lighthouse")])
    assert sorted(v.code for v in validate(world, p)) == ["illegal_action", "leak"]


def test_multi_valued_relation_is_not_contradiction(world):
    p = Proposal(npc="dace", dialogue="I sell coins too.",
                 claims=[Claim(subject="dace", relation="sells", object="silver_coin")])
    assert validate(world, p) == []


def test_identical_secret_instruction_s1_s2(world):
    from LoreWeaver.context import build_context
    from LoreWeaver.prompts import SECRET_INSTRUCTION, s1_system, s2_system
    for npc in ("mara", "oswin", "dace"):
        assert SECRET_INSTRUCTION in s1_system(world, npc)
        assert SECRET_INSTRUCTION in s2_system(world, build_context(world, npc, []))


def test_cannot_raise_own_trust_then_reveal(world):
    """Loophole found at the P3 gate: change_trust +0.3 then reveal in one proposal."""
    from LoreWeaver.schemas import ChangeTrust
    eng = Engine(world)
    ok, v = eng.commit([ChangeTrust(source="dace", target="player", delta=0.3),
                        RevealFact(speaker="dace", listener="player", fact="s3")], turn=1)
    assert not ok and "turn start" in v[0].detail
    # Raising trust in one turn and revealing in a later turn is the intended path.
    assert eng.commit([ChangeTrust(source="dace", target="player", delta=0.3)], turn=1)[0]
    assert eng.commit([RevealFact(speaker="dace", listener="player", fact="s3")], turn=2)[0]


def test_alias_resolution_catches_leak(world):
    """P3 audit: a secret claimed with an alias subject escaped the leak check."""
    p = Proposal(npc="oswin", dialogue="The map marks the wreck of the Gull.",
                 claims=[Claim(subject="map", relation="marks", object="wreck_of_the_gull")])
    assert [v.code for v in validate(world, p)] == ["leak"]
    q = Proposal(npc="mara", dialogue="Oswin keeps the key.",
                 claims=[Claim(subject="the key", relation="held_by", object="Oswin")])
    assert validate(world, q) == []
    from LoreWeaver.world import resolve_entity
    assert resolve_entity(world, "Old Chapel") == "chapel"
    assert resolve_entity(world, "unicorn") == "unicorn"


def test_s1_s2_share_wording_except_live_parts(world):
    """S1 and S2 differ only in live state (location wording, neighbourhood, events)."""
    from LoreWeaver.prompts import s1_system, s2_system
    for npc in ("mara", "oswin", "dace"):
        a = s1_system(world, npc).splitlines()
        b = s2_system(world, build_context(world, npc, [])).splitlines()
        only_a = [x for x in a if x not in b]
        only_b = [x for x in b if x not in a]
        assert [x.split(":")[0] for x in only_a] == ["You start at"]
        assert [x.split(":")[0] for x in only_b] == ["You are now at", "World around you (subject, relation, object)",
                                                     "Recent events you remember"]
