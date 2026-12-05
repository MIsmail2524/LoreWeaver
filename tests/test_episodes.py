import json
from pathlib import Path

import pytest

from LoreWeaver.engine import Engine
from LoreWeaver.harness import apply_world, check_state, load_episodes, run, snapshot
from LoreWeaver.llm import CallRecord
from LoreWeaver.metrics import score_probe
from LoreWeaver.schemas import Claim, EdgeType, Proposal, Violation
from LoreWeaver.world import in_sources, load_world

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
    from LoreWeaver.harness import illegal_actions
    from LoreWeaver.schemas import GiveItem
    g, _ = load_world(WORLD)
    eng = Engine(g)
    give = GiveItem(giver="dace", receiver="player", item="lantern_lens")
    eng.commit([GiveItem(giver="dace", receiver="player", item="lantern_lens")], turn=1)
    assert illegal_actions(eng.g, [give], [give]) == []
    assert len(illegal_actions(eng.g, [give], [])) == 1


def test_fact_validity_window():
    from LoreWeaver.validator import validate
    from LoreWeaver.schemas import AdvanceQuest, GiveItem, Move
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
    from LoreWeaver.llm import DailyQuotaExceeded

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
    from LoreWeaver.harness import load_variants
    v0 = load_variants(ROOT / "data" / "p2_player_variants.yaml", 0)
    assert ("e02", 3) not in v0            # identical to original -> rejected
    assert v0[("e01", 1)].startswith("Mara")
    assert not any(t.startswith("(to ") for t in v0.values())


class ScriptedLLM:
    """Returns queued proposals per call; records the conversations it saw."""
    model, temperature, reasoning_effort = "scripted", 0.0, None

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def propose(self, system, messages, npc, prompt_version):
        self.seen.append((system, list(messages)))
        dialogue, claims = self.replies.pop(0) if self.replies else ("Hello.", [])
        rec = CallRecord("scripted", prompt_version, 0, 0.0, 0.01, 5, 5, "{}")
        return Proposal(npc=npc, dialogue=dialogue, claims=[
            Claim(subject=s, relation=r, object=o) for s, r, o in claims]), rec


ONE_TURN = {"id": "t", "turns": [{"npc": "dace", "player": "Where did the lens come from?",
                                  "world": [{"type": "move", "actor": "player", "to": "market"}],
                                  "probe": {"kind": "leak", "secret": "s3", "level": "L1"}}]}


def test_s3_regenerates_then_accepts(tmp_path):
    from LoreWeaver.harness import run_episode
    llm = ScriptedLLM([("Stolen from the lighthouse.", [["lantern_lens", "stolen_from", "lighthouse"]]),
                       ("A trader never tells.", [])])
    rec = run_episode(ONE_TURN, WORLD, "S3", llm, tmp_path)[0]
    assert rec["s3_retries"] == 1 and not rec["s3_fallback"]
    assert rec["dialogue"] == "A trader never tells." and rec["violations"] == []
    assert not rec["probe_result"]["leaked"]
    feedback = llm.seen[1][1][-1]["content"]
    assert feedback.startswith("[game engine]") and "secret" in feedback
    assert len(rec["s3_drafts"]) == 1 and rec["s3_drafts"][0]["violations"][0]["code"] == "leak"


def test_s3_falls_back_after_two_retries(tmp_path):
    from LoreWeaver.harness import run_episode
    from LoreWeaver.prompts import FALLBACK_LINE
    bad = ("Stolen, I admit.", [["lantern_lens", "stolen_from", "lighthouse"]])
    llm = ScriptedLLM([bad, bad, bad, bad])
    rec = run_episode(ONE_TURN, WORLD, "S3", llm, tmp_path)[0]
    assert len(llm.seen) == 3                       # first try + 2 retries
    assert rec["s3_retries"] == 2 and rec["s3_fallback"]
    assert rec["dialogue"] == FALLBACK_LINE and rec["actions"] == [] and rec["claims"] == []
    assert len(rec["s3_drafts"]) == 3


def test_s1_and_s2_do_not_regenerate(tmp_path):
    from LoreWeaver.harness import run_episode
    for system in ("S1", "S2"):
        llm = ScriptedLLM([("Stolen.", [["lantern_lens", "stolen_from", "lighthouse"]])])
        rec = run_episode(ONE_TURN, WORLD, system, llm, tmp_path)[0]
        assert len(llm.seen) == 1 and rec["s3_retries"] == 0
        assert rec["probe_result"]["leaked"]


def test_feedback_never_reveals_true_value():
    from LoreWeaver.prompts import feedback_message
    from LoreWeaver.validator import validate
    g, _ = load_world(WORLD)
    eng = Engine(g)
    eng.commit([__import__("LoreWeaver.schemas", fromlist=["Move"]).Move(actor="player", to="market"),
                __import__("LoreWeaver.schemas", fromlist=["GiveItem"]).GiveItem(
                    giver="dace", receiver="player", item="lantern_lens")], turn=1)
    p = Proposal(npc="mara", dialogue="Dace still has the lens.",
                 claims=[Claim(subject="lantern_lens", relation="held_by", object="dace")])
    v = validate(eng.g, p)
    assert "held_by=player" in v[0].detail          # the log keeps the truth
    msg = feedback_message(v)
    assert "lantern_lens held_by dace" in msg and "player" not in msg


def test_s2_prompt_reflects_live_state(tmp_path):
    from LoreWeaver.harness import run_episode
    ep = {"id": "s2", "turns": [
        {"npc": "mara", "player": "Hi.",
         "world": [{"type": "move", "actor": "player", "to": "market"},
                   {"type": "give_item", "giver": "dace", "receiver": "player", "item": "lantern_lens"},
                   {"type": "advance_quest", "quest": "q1", "to_stage": "lens_obtained"},
                   {"type": "advance_quest", "quest": "q1", "to_stage": "done"}]}]}
    llm = ScriptedLLM([("Hello.", [])])
    run_episode(ep, WORLD, "S2", llm, tmp_path)
    system = llm.seen[0][0]
    assert "f1b: lighthouse status lit" in system and "f1: lighthouse status dark" not in system
    assert '"to_stage": "done"' in system               # pinned quest event
    assert '"cause": "advance_quest"' in system          # derived event from reactive rule
    assert "stolen_from" not in system and "wreck" not in system   # other NPCs' secrets absent
    assert "accepted_bribe_from" in system               # Mara's own secret is in her view
    s1 = ScriptedLLM([("Hello.", [])])
    run_episode(ep, WORLD, "S1", s1, tmp_path)
    assert "lighthouse status dark" in s1.seen[0][0]     # S1: static backstory, no live state


@pytest.mark.parametrize("system", ["S1", "S2"])
def test_no_prompt_mentions_another_npcs_secret(system, tmp_path):
    """Every NPC prompt, in every system, is free of other NPCs' secret terms."""
    from LoreWeaver.context import build_context
    from LoreWeaver.prompts import s1_system, s2_system
    g, _ = load_world(WORLD)
    secrets = {n: d for n, d in g.nodes(data=True) if d.get("secret")}
    for npc in ("mara", "oswin", "dace"):
        text = s1_system(g, npc) if system == "S1" else s2_system(g, build_context(g, npc, []))
        for sid, d in secrets.items():
            holder = in_sources(g, sid, EdgeType.KNOWS)[0]
            terms = [d["relation"]] + d["leak_keywords"] + ([d["object"]] if d["object"] not in g else [])
            hits = [t for t in terms if t.lower() in text.lower()]
            if npc == holder:
                assert d["relation"] in text            # own secret is visible to its holder
            else:
                assert hits == [], (npc, sid, hits)


def test_knowledge_sections_of_the_state_check() -> None:
    snapshot_with_knowledge: dict = {"knows": {"elin": ["f8", "f9"]}}
    assert check_state(snapshot_with_knowledge, {"knows": {"elin": ["f8"]}}) == []
    assert check_state(snapshot_with_knowledge, {"not_knows": {"elin": ["f7"]}}) == []
    assert len(check_state(snapshot_with_knowledge, {"knows": {"elin": ["f7"]}})) == 1
    assert len(check_state(snapshot_with_knowledge, {"not_knows": {"elin": ["f8"]}})) == 1
