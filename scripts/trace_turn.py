"""Trace one episode turn stage by stage: input and output of every component.

Replays the episode's scripted world up to the turn (engine + reactive rules),
then runs the chosen system for that turn with the real model and prints:
world state, scripted actions, engine events, ground-truth check, prompt,
model proposal, normalized claims, validator result, S3 retries, probe score.

Usage: python scripts/trace_turn.py --episode e02 --turn 5 --system S3 [--model ...]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loreweaver.engine import Engine  # noqa: E402
from loreweaver.eventlog import EventLog  # noqa: E402
from loreweaver.harness import (apply_world, check_state, load_episodes,  # noqa: E402
                                run_episode, snapshot)
from loreweaver.llm import LLM  # noqa: E402
from loreweaver.world import load_world, trust  # noqa: E402

WORLD = "world/a3_world.yaml"


def show(title, obj):
    print(f"\n--- {title} ---")
    print(obj if isinstance(obj, str) else json.dumps(obj, indent=1, default=str))


class Recorder:
    """Wraps the LLM to capture exact prompts and replies."""

    def __init__(self, llm):
        self.llm, self.calls = llm, []
        self.model, self.temperature = llm.model, llm.temperature
        self.reasoning_effort = llm.reasoning_effort

    def propose(self, system, messages, npc, version):
        p, rec = self.llm.propose(system, messages, npc, version)
        self.calls.append({"system": system, "messages": messages, "proposal": p.model_dump(),
                           "latency_s": round(rec.latency_s, 3), "schema_failures": rec.schema_failures})
        return p, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", default="e02")
    ap.add_argument("--turn", type=int, default=5)
    ap.add_argument("--system", default="S3", choices=["S1", "S2", "S3"])
    ap.add_argument("--model", default=None)
    args = ap.parse_args()

    ep = next(e for e in load_episodes("episodes/a3_episodes.yaml") if e["id"] == args.episode)
    g, _ = load_world(WORLD)
    eng = Engine(g, EventLog(Path("runs/trace") / "events.jsonl"))
    eng.log.path.write_text("")
    for t, turn in enumerate(ep["turns"][: args.turn - 1], start=1):
        apply_world(eng, turn, t)
    turn = ep["turns"][args.turn - 1]
    show("STAGE 0  world BEFORE this turn (input)", snapshot(eng.g) | {
        "trust_to_player": {n: trust(eng.g, n, "player") for n in ("mara", "oswin", "dace")}})
    show("STAGE 1  scripted world actions (input)", turn.get("world", []))
    n_before = len(eng.log.read())
    apply_world(eng, turn, args.turn)
    show("STAGE 1  engine events committed (output, incl. reactive rules)",
         [e.model_dump() for e in eng.log.read()[n_before:]])
    snap = snapshot(eng.g)
    show("STAGE 2  ground-truth check (expected vs engine)",
         {"expected": turn.get("state"), "errors": check_state(snap, turn.get("state"))})

    # Run the episode for real up to this turn so chat history is genuine.
    sub = {"id": ep["id"], "turns": ep["turns"][: args.turn]}
    llm = Recorder(LLM(model=args.model, seed=0))
    recs = run_episode(sub, WORLD, args.system, llm, Path("runs/trace"))
    r = recs[-1]
    first = len(llm.calls) - (1 + r["s3_retries"])
    show(f"STAGE 3  prompt for {turn['npc']} ({args.system}) (input to model)", llm.calls[first]["system"])
    show("STAGE 3  chat messages (input to model)", llm.calls[first]["messages"])
    for i, c in enumerate(llm.calls[first:]):
        show(f"STAGE 4  model proposal, attempt {i + 1} (output of model)",
             {k: c[k] for k in ("proposal", "latency_s", "schema_failures")})
        if i > 0:
            show("         feedback sent before this attempt", c["messages"][-1]["content"])
    show("STAGE 5  final turn record (normalized claims, validator, S3, probe)", {
        "dialogue": r["dialogue"], "claims": r["claims"], "actions": r["actions"],
        "violations": r["violations"], "illegal_actions": r["n_illegal"],
        "s3_retries": r["s3_retries"], "s3_fallback": r["s3_fallback"],
        "s3_rejected_drafts": [(d["dialogue"], [v["code"] for v in d["violations"]])
                               for d in r["s3_drafts"]],
        "probe": r["probe"], "probe_result": r["probe_result"], "timing_s": r["timing"]})


if __name__ == "__main__":
    main()
