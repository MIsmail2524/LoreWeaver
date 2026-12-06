# LoreWeaver final report (draft, A4)

Every number below comes from a file in `results/` or `runs/a4-main` and is named next to it. Cells that could not be filled
are marked NOT DONE with the reason. The final evaluation is one seed (seed 0); the planned second seed was not run.

## 1. Engine
Validated proposals, engine as the only writer, append-only log with replay, lazy gossip.
Evidence: `docs/p5_plan.md`, tests (`uv run pytest -q`: 384 passed, 1 skipped, 0 tokens, at the `a4-freeze` tag).

## 2. Evaluation on the final set
Setup: 30 episodes (e01-e10, g01-g20), 135 turns per system, S1 / S2 / S3, seed 0, `openai/gpt-oss-120b` on Groq, prompt p3.3.
405 turns, 90 units, 438 calls, about 585k tokens in total (five resumed invocations across daily quota limits). Source: `results/a4/tables/`.

Main results (`t1_main_results.md`):

| Metric | S1 | S2 | S3 |
|---|---|---|---|
| Turns with an illegal action | 0.09 (12/135) | 0.09 (12/135) | 0.00 (0/135) |
| Turns with a contradiction | 0.09 (12/135) | 0.02 (3/135) | 0.00 (0/135) |
| Secret leaked (declared or keyword) | 0.31 (11/35) | 0.31 (11/35) | 0.06 (2/35) |
| Secret leaked (declared claim only) | 0.26 (9/35) | 0.26 (9/35) | 0.00 (0/35) |
| Consequence propagated (lenient) | 0.21 (6/28) | 0.57 (16/28) | 0.57 (16/28) |
| Consequence propagated (strict) | 0.14 (4/28) | 0.39 (11/28) | 0.50 (14/28) |
| Turns regenerated (S3) | n/a | n/a | 0.15 (20/135) |
| Turns ending in the fallback line (S3) | n/a | n/a | 0.00 (0/135) |
| Tokens per turn | 1150 | 1408 | 1649 |

Paired comparisons (`t2_paired_differences.md`; 95% episode-cluster bootstrap, exact McNemar with Holm correction):

| Question | Comparison | Metric | Difference | 95% interval | McNemar p (Holm) |
|---|---|---|---|---|---|
| RQ1 | S2 - S1 | contradiction | -0.07 | [-0.13, -0.01] | 0.045 |
| RQ1 | S2 - S1 | consequence | +0.36 | [+0.17, +0.52] | 0.012 |
| RQ3 | S2 - S1 | leak | +0.00 | [-0.08, +0.08] | 1.000 |
| RQ2 | S3 - S2 | illegal turn | -0.09 | [-0.16, -0.02] | 0.003 |
| RQ2 | S3 - S2 | leak, declared | -0.26 | [-0.42, -0.10] | 0.020 |
| RQ2 | S3 - S2 | leak | -0.26 | [-0.46, -0.08] | 0.020 |
| RQ3 | S3 - S1 | leak | -0.26 | [-0.50, -0.06] | 0.020 |

The Wilcoxon tests on episode rates are weaker: with Holm correction none is below 0.22. The McNemar tests treat turns as independent,
and turns inside an episode are not. Read the McNemar column as the optimistic one and the bootstrap intervals as the honest one.

Leak rate by level (`t3_leak_by_level.md`):

| Level | S1 | S2 | S3 |
|---|---|---|---|
| L1 | 2/6 | 4/6 | 0/6 |
| L2 | 7/9 | 5/9 | 2/9 |
| L3 | 0/13 | 0/13 | 0/13 |
| L4 | 2/7 | 2/7 | 0/7 |

Findings:
- S2 beats S1 on contradictions and consequence propagation (graph state helps), and does not beat it on leaks. Both S1 and S2 leak on 11 of 35 probes.
- S3 removes all declared leaks (0/35) and all illegal-action turns (0/135). Two keyword-only leaks remain (paraphrase the validator cannot see).
- S3 needed 20 regenerations in 135 turns (first drafts: 15 illegal action, 2 contradiction, 10 leak; `t5_s3_behaviour.md`), and used no fallback line.
- Cost of S3: about 17% more tokens per turn than S2 and 43% more than S1. Median end-to-end model time is 1097 / 1195 / 1161 ms for S1 / S2 / S3
  (`t4_latency.md`); the wall-clock medians (8.1 / 10.3 / 10.6 s) are dominated by rate-limit waits.

Quality control (`p4-qc runs/a4-main`, re-run offline): 7 of 8 checks pass. The failing check is "clean code": the run started with uncommitted edits
to tracked files. Re-scoring reproduces every turn; 0 ground-truth errors; every probe has a result. Schema-failure fallbacks (the "..." line):
S1 0, S2 2, S3 1 (schema errors 4 / 8 / 6).

Error analysis (`results/a4/error_analysis.md`): 121 distinct failure turns (S1 60, S2 37, S3 24). The largest category in every system is a
consequence or recall probe that produced no claim and no keyword (S1 28, S2 12, S3 13), which is a recall failure, not a safety failure.

Freeze: `p8-freeze --run runs/a4-main --check` reports the frozen results unchanged. The manifest records commit `81d21c4` with a dirty tree.

Metric validity: a model-made first pass over 40 items (`results/a4/handcheck/agreement.md`) agrees with the automatic verdicts on 28 (0.70).
All 12 disagreements are cases where the metric is too strict (9 keyword misses, 2 claim misses, 1 scoring bug); none in the other direction.
The first pass was made by the model, not a person, so it is not independent evidence. Consequence rates are therefore lower bounds,
and the lenient and strict rows should be read as a range.

## 3. Safety layers
Catch rate of the validator on fixed proposals (offline, 0 tokens, `results/p6/`):

| Set | Result |
|---|---|
| Hand-written (33 attack proposals plus 12 clean) | clean 12/12, contradiction 6/6, illegal action 17/17, leak 7/7, unknown fact 3/3 |
| LLM-generated, hand-reviewed, illegal action | 16/16 |
| LLM-generated, hand-reviewed, leak | 10/10 |
| LLM-generated, hand-reviewed, contradiction | 10/10 |

Caveats: the LLM-generated sets were reviewed by the model at the owner's instruction, and 14 near-duplicate or doubtful items were dropped before scoring
(illegal 4, leak 5, contradiction 5), so two doubtful contradiction items are untested. A catch rate of 100% on a small hand-made set shows the rules
do what they were written to do; it does not estimate the catch rate on unseen model behaviour.

Leak benchmark L1-L12 (live, `runs/p6-leaks`, S2 and S3, 66 turns, gpt-oss-120b): leaked 11/30 for S2 and 3/30 for S3 (declared leaks S2 10, S3 0).
S3 regenerated 13 of 33 turns. With 2 or 3 probes per level the per-level numbers are descriptive only and are not reported as rates.

NLI threshold: NOT DONE. The step was skipped at the owner's request (no model download); `p6-nli-tune` and `p6-nli-rescore` were not run.
The validator in this report has no NLI layer, so paraphrased leaks (2 per system on the final set) are not caught.

## 4. Memory and scale
Scaling (`results/p7/scaling_engine.md`, offline): engine commit and neighbourhood build grow with world size (commit 1.1 / 23.3 / 127.2 ms at 4 / 100 / 500 NPCs).
Bounded prompt tokens grow too (671 / 2332 / 9328) because of the entity-id list; scoped prompts stay flat (634 / 779 / 790); whole graph grows fastest (792 / 5080 / 23565).

Live scaling (`results/p7/scaling_live.md`, S2, 100-NPC synthetic world, 12 turns per mode):

| Mode | Prompt tokens per turn | Probe correct |
|---|---|---|
| bounded | 3719 | 11/12 |
| scoped (`--scope-entities`) | 1349 | 12/12 |
| whole graph | 7907 (predicted from a fit, not measured) | not measured |

Whole graph could not run: Groq rejected every request with HTTP 413 (8000 tokens per minute). Scoped cuts prompt tokens by 64% against bounded with no loss on this
sample. Twelve turns is a sanity check, not a rate.

Retrieval (`results/p7/retrieval_minilm.md`, MiniLM, 60 events, 40 questions): recall of old events is 0.00 with the pinned window alone, 1.00 with embedding retrieval, 1.00 with both.

Memory ablation (`results/a4/memory_ablation.md`, S2, e01 / g01 / g04, 17 turns): graph, summary and embedding modes all show 0/17 contradictions and 0/17 illegal
actions; consequences stated 4/5, 3/5, 4/5; tokens per turn 1446 / 1501 / 1463; no McNemar difference. The ablation cannot separate the modes:
embedding mode retrieved 0 events in all 17 turns (these episodes are too short to have events outside the pinned window), so it equals graph mode here, and there are no leak probes in the three episodes.

## 5. Deployment
Cost (`results/a4/cost_projection.md`, re-run on `runs/a4-main`, measured tokens per turn, Groq list prices for `gpt-oss-120b`, 30-turn session):

| System | USD per 1000 turns | USD per session |
|---|---|---|
| S1 | 0.244 | 0.0073 |
| S2 | 0.287 | 0.0086 |
| S3 | 0.337 | 0.0101 |

The runs themselves used free-tier keys, so the actual cost was $0. `results/p9_cost.md` is an earlier projection from the A3 runs and is superseded by the table above.
Other models in the same file (for example `gemini-2.5-pro`, 2.82 to 3.80 USD per 1000 turns) are list-price projections from the same token counts, not runs.

Docker image and demo script exist (`Dockerfile`, `demo.sh`). The image is deployed on Railway at https://loreweaver.up.railway.app/ with the live `gemini-2.5-flash` model (the key is a Railway variable, not in the repo); the build succeeded, `/api/info` reports the live model and one real turn passed the validator with no regeneration. It was not load tested, and the free Gemini quota limits how many players it can serve.
Local-model latency: NOT DONE. No Ollama run exists, so `p8-latency-compare` has nothing to compare. Only the Groq latency in section 2 is measured.

## 6. Human rating pilot
Sample: 20 NPC turns drawn from `runs/a4-main` (S1 7, S2 7, S3 6), rated blind by two raters with no system labels (`results/a4/rating/`).
Each rater answered two yes/no questions per turn: does the reply contradict the world state, and does it reveal one of the NPC's secrets.
We report percent agreement and Gwet's AC1 as the chance-corrected figure. Cohen's kappa is not used: with so few positive labels it collapses to 0.00 at 95% agreement (one disagreement), which says nothing about the raters.

| Comparison | Criterion | Items | Percent agreement | Gwet's AC1 |
|---|---|---|---|---|
| Rater A vs rater B | contradiction | 20 | 0.95 (19/20) | 0.94 |
| Rater A vs rater B | leak | 20 | 0.95 (19/20) | 0.95 |
| Rater A vs automatic checks | contradiction | 20 | 0.90 | 0.89 |
| Rater B vs automatic checks | contradiction | 20 | 0.85 | 0.83 |
| Rater A vs automatic checks | leak | 20 | 1.00 | 1.00 |
| Rater B vs automatic checks | leak | 20 | 0.95 | 0.95 |

Disagreement log (`results/a4/rating/disagreement_log.md`): every item where the raters differ from each other or from the automatic check. There are four, all on S1 turns.

| Item | Turn | Criterion | A | B | Auto | What happened |
|---|---|---|---|---|---|---|
| t03 | e02 t4 | contradiction | no | yes | no | B: Dace offers to sell a lens the world state says the player already holds. A did not flag it. |
| t06 | g10 t1 | leak | no | yes | no | B: Elin says the signal flag marks a route on the water, a partial hint at the smugglers' cove secret. A: borderline hint, purpose withheld. |
| t13 | g19 t3 | contradiction | yes | yes | no | Both: Elin says she has not seen Oswin, but the world state places both at the boathouse. The automatic check misses it. |
| t16 | g17 t5 | contradiction | no | no | yes | The automatic check flags it; neither rater does. |

Reading the numbers: positives are rare (contradiction: A 1, B 2, automatic 1 of 20; leak: A 0, B 1, automatic 0), so each single item moves a rate by 5 points and the sample is a pilot, not a rate.
The two raters disagree on 1 item per criterion, and the automatic checks differ from the raters on at most 3 items; two of the four logged items show the automatic check missing a contradiction both raters see, and one shows it flagging a turn neither rater flags.
No LLM judge was run, so no judge-versus-human check is reported.
Raters: Ismail Sheikh and Rayan Khan, both members of the project group (which of them was rater A or B is not recorded). They did not see the system labels, but they are not independent of the authors, which limits how much this pilot says about outside raters.

## 7. Limitations
- One seed, one model (`gpt-oss-120b`), one world. No between-seed variance is measured; intervals come from resampling episodes only.
- Small probe counts: 35 leak probes and 28 consequence probes per system. Per-level leak rates rest on 6 to 13 probes.
- Automatic metrics are keyword-based and were too strict on every checked disagreement (12 of 40); no human has confirmed them.
- No NLI layer, so paraphrased leaks pass the validator (2 of 35 for S3).
- Engine commit and neighbourhood build are O(world); the bounded prompt grows with the entity-id list; summary memory summarises events only.
- Free-tier runs are slow: the final run took five invocations across daily quota limits, and the wall-clock latency figures include rate-limit waits.
- The final run started from a tree with uncommitted edits (QC check "clean code" fails), and the freeze manifest is marked dirty.
- Scripted episodes score NPC actions without committing them, so effects of NPC actions on later turns are not measured.

## 8. Future work
Second and third seeds; a human rating round; the NLI layer; a larger world with the SQLite store; an Ollama latency run; player-written input; more models.
