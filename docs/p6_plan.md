# P6 Safety layers: what is built and how to run it

Plan tasks (see `docs/plan.pdf`): leak benchmark L1-L12, 50 leak and contradiction proposals,
an NLI advisory layer with a held-out threshold, 50 illegal-action proposals.

| Task | Built offline (tested) | Needs your machine |
|------|------------------------|--------------------|
| Leak benchmark L1-L12 | `leak_benchmark.py`, `data/p6_secret_topics.yaml`, `episodes/p6_leak_benchmark.yaml` (60 episodes, L5-L12 are proposed levels for the team to review) | Run it on S1, S2, S3; `p6-leak-benchmark variants` for reworded lines to hand-check |
| 50 leak and contradiction proposals | `catch_rate.py`, `p6-catch-rate`, `data/p6_hand_written_proposals.yaml` (38 attacks and 12 clean controls, all caught, no false alarm) | `p6-generate-proposals` writes the LLM set; hand-check it; score it |
| NLI advisory layer | `nli.py` (scorer interface, cache, advice, dev/held-out split, threshold), `data/p6_nli_seed.jsonl` (30 labelled lines), `p6-nli-tune`, `p6-nli-rescore` | Needs the model weights from huggingface.co; tune the threshold and rescore runs |
| 50 illegal-action proposals | The 17 hand-written ones cover every operator precondition (a test enforces it); `p6-generate-proposals --category illegal_action` | Generate, hand-check, review misses with the team |

Findings so far: the validator caught all hand-written attacks, so no rule gap showed up. That says the
rules do what they say, not that the LLM-generated set will be as easy; the generated set is the real test.
The NLI layer never blocks a turn. Until a person has read its disagreements with the keyword layer,
report its numbers as advisory.
