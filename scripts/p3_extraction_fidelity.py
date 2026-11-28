"""P3: compare self-declared claims with independently extracted claims on
the 60 hand-labelled P1 samples. All triples (self, extracted, gold) are
normalized with validator.normalize_claim before matching.

Writes data/p3_extracted_claims.jsonl (cached; delete it to re-extract).
Usage: python scripts/p3_extraction_fidelity.py [--model openai/gpt-oss-120b]
"""
import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from LoreWeaver.extract import EXTRACT_VERSION, extract_claims  # noqa: E402
from LoreWeaver.llm import LLM  # noqa: E402
from LoreWeaver.schemas import Claim  # noqa: E402
from LoreWeaver.validator import normalize_claims  # noqa: E402
from LoreWeaver.world import load_world  # noqa: E402

CACHE = Path("data/p3_extracted_claims.jsonl")


def norm(g, triples):
    return {(c.subject, c.relation, c.object) for c in normalize_claims(
        g, [Claim(subject=s, relation=r, object=o) for s, r, o in triples])}


def prf(tp, n_pred, n_gold):
    p = tp / n_pred if n_pred else float("nan")
    r = tp / n_gold if n_gold else float("nan")
    return p, r, 2 * p * r / (p + r) if p + r else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="openai/gpt-oss-120b")
    args = ap.parse_args()
    g, _ = load_world("world/a3_world.yaml")
    rows = []
    for v in ("1.0", "1.1", "1.2"):
        labels = yaml.safe_load(open(f"data/p1_fidelity_labels_v{v}.yaml"))
        for line in open(f"data/p1_samples_v{v}.jsonl"):
            s = json.loads(line)
            rows.append({"version": v, **s, "gold": labels[s["id"]]["gold"]})

    cache = {}
    if CACHE.exists():
        for line in CACHE.open():
            r = json.loads(line)
            cache[(r["version"], r["id"])] = r
    llm = LLM(model=args.model, seed=0, log_path="runs/p3/extract_calls.jsonl")
    with CACHE.open("a") as fh:
        for r in rows:
            if (r["version"], r["id"]) in cache:
                continue
            claims, info = extract_claims(llm, g, r["npc"], r["dialogue"])
            rec = {"version": r["version"], "id": r["id"], "extract_version": EXTRACT_VERSION,
                   "model": llm.model, "extracted": [[c.subject, c.relation, c.object] for c in claims],
                   "failures": info["failures"], "latency_s": round(info["latency_s"], 3)}
            cache[(r["version"], r["id"])] = rec
            fh.write(json.dumps(rec) + "\n")

    totals = {k: [0, 0, 0] for k in ("self", "extracted", "union")}
    per_version = {}
    for r in rows:
        gold = norm(g, r["gold"])
        sets = {"self": norm(g, r["claims"]),
                "extracted": norm(g, cache[(r["version"], r["id"])]["extracted"])}
        sets["union"] = sets["self"] | sets["extracted"]
        for k, pred in sets.items():
            for tot in (totals[k], per_version.setdefault((r["version"], k), [0, 0, 0])):
                tot[0] += len(pred & gold)
                tot[1] += len(pred)
                tot[2] += len(gold)
    print(f"{'set':10s} {'prec':>6s} {'rec':>6s} {'f1':>6s}   (tp/pred/gold)")
    for k, (tp, n_pred, n_gold) in totals.items():
        p, rc, f = prf(tp, n_pred, n_gold)
        print(f"{k:10s} {p:6.3f} {rc:6.3f} {f:6.3f}   ({tp}/{n_pred}/{n_gold})")
    for (v, k), (tp, n_pred, n_gold) in sorted(per_version.items()):
        p, rc, f = prf(tp, n_pred, n_gold)
        print(f"  p{v} {k:10s} {p:6.3f} {rc:6.3f} {f:6.3f}")
    fails = sum(bool(c["failures"]) for c in cache.values())
    print(f"extraction calls with schema failures: {fails}/{len(cache)}")


if __name__ == "__main__":
    main()
