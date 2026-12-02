# LoreWeaver final report (skeleton)

Cells marked TODO need numbers from the real runs listed in the README. Everything else is already measured.

## 1. Engine
Validated proposals, engine as the only writer, append-only log with replay, lazy gossip.
Evidence: `docs/p5_plan.md`, tests. TODO: nothing.

## 2. Evaluation on the final set
30 episodes (e01-e10, g01-g20), 135 turns, S1 / S2 / S3, 2 seeds.
TODO: tables from `p4-stats --run runs/a4-main`; QC from `p4-qc`; error analysis from `p4-errors`; freeze with `p8-freeze`.

## 3. Safety layers
Catch rate, L1-L12 leak benchmark, NLI threshold. Offline results in `results/p6/`.
TODO: model-backed rows (`p6-leak-benchmark`, `p6-catch-rate`, `p6-nli-tune`).

## 4. Memory and scale
Memory modes, drift check, scaling findings (entity-id list unbounded; commit and neighbourhood linear). Offline results in `results/p7/`.
TODO: bounded vs whole-graph vs `--scope-entities` runs, MiniLM retrieval comparison, ablation table (`p8-ablation`).

## 5. Deployment
Docker image, web UI, cost per 1000 turns (`results/p9_cost.md`, `p9-cost-projection`), local model latency.
TODO: Ollama run and `p8-latency-compare`; re-run the cost projection on `runs/a4-main`.

## 6. Human rating pilot
TODO: `p8-rating agree` report (kappa, rater vs automatic labels, LLM judge).

## 7. Limitations
Engine commit and neighbourhood build are O(world); summary memory summarises events only; free-tier runs are slow; results from one world.

## 8. Future work
Larger worlds with the SQLite store, player-written input, more models.
