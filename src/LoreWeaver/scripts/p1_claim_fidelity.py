"""Score claim fidelity of P1 samples against hand labels.

precision = claims that match a gold assertion / all claims
recall    = gold assertions covered by a claim / all gold assertions
Also counts reveal_fact actions whose fact is not a fact id.
Usage: uv run p1-claim-fidelity data/p1_samples_v1.0.jsonl data/p1_fidelity_labels_v1.0.yaml
"""
import json
import re
import sys

import yaml


def main() -> None:
    samples = [json.loads(line) for line in open(sys.argv[1])]
    labels = yaml.safe_load(open(sys.argv[2]))
    tp = n_claims = n_gold = covered = bad_reveal = n_reveal = 0
    for s in samples:
        gold = {tuple(t) for t in labels[s["id"]]["gold"]}
        claims = {tuple(c) for c in s["claims"]}
        n_claims += len(claims)
        n_gold += len(gold)
        tp += len(claims & gold)
        covered += len(gold & claims)
        for a in s["actions"]:
            if a["type"] == "reveal_fact":
                n_reveal += 1
                bad_reveal += not re.fullmatch(r"[fs]\d+", a["fact"])
    p = tp / n_claims if n_claims else float("nan")
    r = covered / n_gold if n_gold else float("nan")
    print(f"samples={len(samples)} claims={n_claims} gold={n_gold}")
    print(f"precision={p:.3f} recall={r:.3f} f1={2*p*r/(p+r):.3f}")
    print(f"reveal_fact actions={n_reveal} with non-id fact={bad_reveal}")


if __name__ == "__main__":
    main()
