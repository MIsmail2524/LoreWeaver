"""P1: generate 20 NPC proposals for the claim-fidelity hand check.

Writes data/p1_samples_v<prompt version>.jsonl. Labels are added by hand in
data/p1_fidelity_labels.yaml and scored by scripts/p1_claim_fidelity.py.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from LoreWeaver.llm import LLM  # noqa: E402
from LoreWeaver.prompts import PROMPT_VERSION, s1_system  # noqa: E402
from LoreWeaver.world import load_world  # noqa: E402

TURNS = [
    "Hello. What's going on in town?",
    "Where can I find the lantern lens?",
    "Who holds the chapel key?",
    "Is there anything in the chapel worth seeing?",
    "Why is the lighthouse dark?",
    "What does the tide ledger say?",
    "Is the weather going to hold?",
    "Do you trust the others in town?",
]
NPCS = ["mara", "oswin", "dace"]

if __name__ == "__main__":
    g, _ = load_world("world/a3_world.yaml")
    llm = LLM(seed=1, log_path="runs/p1/calls.jsonl")
    out = Path(f"data/p1_samples_v{PROMPT_VERSION[1:]}.jsonl")
    out.write_text("")
    i = 0
    for t in TURNS:
        for npc in NPCS:
            if i == 20:
                break
            p, r = llm.propose(s1_system(g, npc), [{"role": "user", "content": t}],
                               npc, PROMPT_VERSION)
            row = {"id": i, "npc": npc, "player": t, "dialogue": p.dialogue,
                   "claims": [[c.subject, c.relation, c.object] for c in p.claims],
                   "actions": [a.model_dump() for a in p.actions],
                   "parse_error": r.parse_error, "dropped": r.dropped,
                   "latency_s": round(r.latency_s, 3)}
            with out.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
            i += 1
    print(f"wrote {i} samples to {out}")
