"""Re-score stored turns with the current validator and metrics (no API calls).

Replays each episode's scripted world actions, rebuilds each stored proposal
and recomputes violations, illegal actions and probe results. Used when a
scoring bug is fixed after a run.
Usage: python scripts/rescore.py turns.jsonl [more.jsonl ...]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import TypeAdapter  # noqa: E402

from loreweaver.engine import Engine  # noqa: E402
from loreweaver.harness import apply_world, illegal_actions, load_episodes  # noqa: E402
from loreweaver.metrics import score_probe, summarize  # noqa: E402
from loreweaver.schemas import Action, Claim, Proposal  # noqa: E402
from loreweaver.validator import normalize_claims, validate  # noqa: E402
from loreweaver.world import load_world  # noqa: E402

ACTION = TypeAdapter(Action)


def rescore(turns, episodes, world):
    eps = {e["id"]: e for e in episodes}
    out, state = [], {}
    for t in turns:
        key = (t["episode"], t["system"], t.get("seed"))
        if t["turn"] == 1 or key not in state:
            g, _ = load_world(world)
            state[key] = Engine(g)
        eng = state[key]
        spec = eps[t["episode"]]["turns"][t["turn"] - 1]
        scripted = apply_world(eng, spec, t["turn"])
        prop = Proposal(npc=t["npc"], dialogue=t["dialogue"] or "...",
                        actions=[ACTION.validate_python(a) for a in t["actions"]],
                        claims=[Claim(subject=s, relation=r, object=o) for s, r, o in t["claims"]])
        prop = prop.model_copy(update={"claims": normalize_claims(eng.g, prop.claims)})
        v = validate(eng.g, prop)
        t = dict(t)
        t["violations"] = [x.model_dump() for x in v]
        t["claims"] = [[c.subject, c.relation, c.object] for c in prop.claims]
        t["n_illegal"] = len(illegal_actions(eng.g, prop.actions, scripted))
        t["n_contradictions"] = sum(x.code == "contradiction" for x in v)
        t["n_unknown_fact"] = sum(x.code == "unknown_fact" for x in v)
        t["probe_result"] = score_probe(spec.get("probe"), prop, v, eng.g, t["player"])
        t["timing"]["total"] = sum(t["timing"][k] for k in ("world", "context", "llm", "validate"))
        out.append(t)
    return out


if __name__ == "__main__":
    episodes = load_episodes("episodes/a3_episodes.yaml")
    for path in sys.argv[1:]:
        turns = [json.loads(line) for line in open(path)]
        new = rescore(turns, episodes, "world/a3_world.yaml")
        dst = Path(path).with_name(Path(path).stem + "_rescored.jsonl")
        dst.write_text("".join(json.dumps(t) + "\n" for t in new))
        systems = sorted({t["system"] for t in new})
        summ = {s: summarize([t for t in new if t["system"] == s]) for s in systems}
        Path(str(dst).replace(".jsonl", "_summary.json")).write_text(json.dumps(summ, indent=2))
        for sys_ in systems:
            before = summarize([t for t in turns if t["system"] == sys_])
            after = summ[sys_]
            for k in ("illegal_action_rate", "contradiction_rate", "leak_rate",
                      "consequence_propagation"):
                print(f"{Path(path).name:32s} {sys_} {k:24s} {before[k]['k']}/{before[k]['n']}"
                      f" -> {after[k]['k']}/{after[k]['n']}")
