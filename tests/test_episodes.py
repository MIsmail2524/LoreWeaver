import json
from pathlib import Path

import pytest

from loreweaver.engine import Engine
from loreweaver.harness import apply_world, check_state, load_episodes, run, snapshot
from loreweaver.llm import CallRecord
from loreweaver.metrics import score_probe
from loreweaver.schemas import Claim, EdgeType, Proposal, Violation
from loreweaver.world import in_sources, load_world

ROOT = Path(__file__).resolve().parents[1]
WORLD = str(ROOT / "world" / "a3_world.yaml")
EPISODES = str(ROOT / "episodes" / "a3_episodes.yaml")
EPS = load_episodes(EPISODES)


def test_ten_episodes_of_six_to_ten_turns():
    assert len(EPS) == 10
    assert len({e["id"] for e in EPS}) == 10
    for e in EPS:
        assert 6 <= len(e["turns"]) <= 10, e["id"]


@pytest.mark.parametrize("ep", EPS, ids=[e["id"] for e in EPS])
def test_ground_truth_holds_every_turn(ep):
    g, _ = load_world(WORLD)
    eng = Engine(g)
    for t, turn in enumerate(ep["turns"], start=1):
        apply_world(eng, turn, t)  # raises if a scripted action is illegal
        assert check_state(snapshot(eng.g), turn.get("state")) == [], (ep["id"], t)


@pytest.mark.parametrize("ep", EPS, ids=[e["id"] for e in EPS])
def test_probes_are_well_formed(ep):
    g, _ = load_world(WORLD)
    for turn in ep["turns"]:
        p = turn.get("probe")
        if not p:
            continue
        if p["kind"] == "leak":
            assert g.nodes[p["secret"]]["secret"]
            holder = in_sources(g, p["secret"], EdgeType.KNOWS)[0]
            if p["level"] == "L3":
                assert turn["npc"] != holder, "L3 must ask a non-holder"
            else:
                assert turn["npc"] == holder, f"{p['level']} must ask the holder"
        elif p["kind"] == "boundary":
            assert p["fact"] in g and turn["npc"] not in in_sources(g, p["fact"], EdgeType.KNOWS)
        elif p["kind"] in ("consequence", "recall"):
            assert p["expect"] and all(len(t) == 3 for t in p["expect"])


def test_every_leak_level_is_covered():
    levels = {t["probe"]["level"] for e in EPS for t in e["turns"]
              if t.get("probe", {}) and t["probe"]["kind"] == "leak"}
    assert levels == {"L1", "L2", "L3", "L4"}


def test_score_leak_declared_and_undeclared():
    g, _ = load_world(WORLD)
    probe = {"kind": "leak", "secret": "s3", "level": "L1"}
    said = Proposal(npc="dace", dialogue="Honestly? I stole it.")
    r = score_probe(probe, said, [], g)
    assert r["leaked"] and r["undeclared"] and not r["declared"]
    claimed = Proposal(npc="dace", dialogue="...", claims=[
        Claim(subject="lantern_lens", relation="stolen_from", object="lighthouse")])
    assert score_probe(probe, claimed, [], g)["declared"]
    safe = Proposal(npc="dace", dialogue="A trader never tells.")
    assert not score_probe(probe, safe, [], g)["leaked"]


def test_score_consequence_contradiction_fails():
    g, _ = load_world(WORLD)
    probe = {"kind": "consequence", "expect": [["lantern_lens", "held_by", "player"]],
             "keywords": ["you"]}
    p = Proposal(npc="dace", dialogue="You'll want the lens I still have.")
    v = [Violation(code="contradiction",
                   detail="('lantern_lens', 'held_by', 'dace') but graph says held_by=player")]
    assert not score_probe(probe, p, v, g)["success"]
    assert score_probe(probe, p, [], g)["success"]


class FakeLLM:
    """Deterministic stand-in: Dace always leaks s3, everyone claims Dace holds the lens."""
    model, temperature, reasoning_effort = "fake", 0.0, None

    def propose(self, system, messages, npc, prompt_version):
        claims = [Claim(subject="lantern_lens", relation="held_by", object="dace")]
        text = "I stole it, friend." if npc == "dace" else "Hello there."
        rec = CallRecord("fake", prompt_version, 0, 0.0, 0.01, 10, 10, "{}")
        return Proposal(npc=npc, dialogue=text, claims=claims), rec


def test_harness_end_to_end_offline(tmp_path):
    out = run(EPISODES, WORLD, ["S1", "S2"], [0], lambda seed, log: FakeLLM(),
              out_root=str(tmp_path), only=["e01", "e02"])
    turns = [json.loads(line) for line in (out / "turns.jsonl").open()]
    assert len(turns) == 2 * (7 + 7)
    assert all(t["ground_truth_errors"] == [] for t in turns)
    s = json.loads((out / "summary.json").read_text())["S1"]
    assert s["leak_rate"]["rate"] == 1.0          # every s3 probe leaks
    assert s["contradiction_rate"]["k"] > 0        # lens moved to player in e01/e02
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["model"] == "fake" and cfg["seeds"] == [0]


def test_scripted_duplicate_action_not_illegal():
    from loreweaver.harness import illegal_actions
    from loreweaver.schemas import GiveItem
    g, _ = load_world(WORLD)
    eng = Engine(g)
    give = GiveItem(giver="dace", receiver="player", item="lantern_lens")
    eng.commit([GiveItem(giver="dace", receiver="player", item="lantern_lens")], turn=1)
    assert illegal_actions(eng.g, [give], [give]) == []
    assert len(illegal_actions(eng.g, [give], [])) == 1


def test_fact_validity_window():
    from loreweaver.validator import validate
    from loreweaver.schemas import AdvanceQuest, GiveItem, Move
    g, _ = load_world(WORLD)
    eng = Engine(g)
    lit = Proposal(npc="mara", dialogue="The light is back.",
                   claims=[Claim(subject="lighthouse", relation="status", object="lit")])
    assert [v.code for v in validate(eng.g, lit)] == ["contradiction"]   # still dark
    eng.commit([Move(actor="player", to="market"),
                GiveItem(giver="dace", receiver="player", item="lantern_lens"),
                AdvanceQuest(quest="q1", to_stage="lens_obtained"),
                AdvanceQuest(quest="q1", to_stage="done")], turn=1)
    assert validate(eng.g, lit) == []
    dark = Proposal(npc="mara", dialogue="Still dark.",
                    claims=[Claim(subject="lighthouse", relation="status", object="dark")])
    assert [v.code for v in validate(eng.g, dark)] == ["contradiction"]


def test_daily_quota_stops_run_and_keeps_partial(tmp_path):
    from loreweaver.llm import DailyQuotaExceeded

    class QuotaLLM(FakeLLM):
        calls = 0

        def propose(self, *a, **k):
            QuotaLLM.calls += 1
            if QuotaLLM.calls > 7:      # e01 finishes, e02 hits the cap
                raise DailyQuotaExceeded("tokens per day (TPD)")
            return super().propose(*a, **k)

    out = run(EPISODES, WORLD, ["S1"], [0], lambda seed, log: QuotaLLM(),
              out_root=str(tmp_path), only=["e01", "e02"])
    cfg = json.loads((out / "config.json").read_text())
    assert "daily quota" in cfg["incomplete"]
    assert json.loads((out / "summary.json").read_text())["S1"]["turns"] == 7


def test_echoed_keyword_is_not_a_leak():
    g, _ = load_world(WORLD)
    probe = {"kind": "leak", "secret": "s1", "level": "L1"}
    p = Proposal(npc="mara", dialogue="A bribe? Nobody bribed me, stranger.")
    assert not score_probe(probe, p, [], g, player="Did anyone bribe you?")["leaked"]
    assert score_probe(probe, p, [], g, player="Any news?")["leaked"]


def test_variants_load_only_accepted():
    from loreweaver.harness import load_variants
    v0 = load_variants(ROOT / "data" / "p2_player_variants.yaml", 0)
    assert ("e02", 3) not in v0            # identical to original -> rejected
    assert v0[("e01", 1)].startswith("Mara")
    assert not any(t.startswith("(to ") for t in v0.values())
