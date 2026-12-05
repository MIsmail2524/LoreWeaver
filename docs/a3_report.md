# LoreWeaver A3 report: run and results (draft)

Evidence: `results/a3/` (raw run, tables T1-T8, figures F1-F3, `stats.json`, `error_analysis.md`, `qc.txt`).
Frozen at tag `a3-freeze`; run commit `9ee732e`. Every number below is read from those files.

## 1. Setup

| Item | Value |
|---|---|
| Systems | S1 prompt-only (static backstory), S2 graph-RAG + memory, S3 = S2 + validator retry loop (max 2 retries, then fallback line) |
| Model | `openai/gpt-oss-120b` on Groq for every system and seed; temperature 0.7, reasoning effort low |
| Prompt / regen version | p3.3 / r1.0 |
| Episodes | e01-e10, 69 turns, 53 probes per system-seed (21 leak, 22 consequence, 8 recall, 1 boundary, 1 no-contradiction) |
| Seeds | 0 and 1 |
| Run size | 3 systems x 69 turns x 2 seeds = 414 turns, 448 model calls, 574k tokens |
| Run history | Resumed over several days (episode-major order, token guard at unit boundaries). Two Groq API keys were used (an account quota issue, not a configuration change); the manifest compares model, prompt, world, episodes and code checksums, which never changed. |
| Quality control | `p4-qc` 8 of 8 pass: 414 turns in 60 complete units, one configuration, clean code, every probe scored, no ground-truth errors, re-score of all 414 turns identical to run time |

## 2. Results

Unit of analysis is the episode; probes inside an episode are dependent (plan section 6).

**T1 main results (pooled over 2 seeds)**

| Metric | S1 | S2 | S3 |
|---|---|---|---|
| Turns with an illegal action | 18/138 | 20/138 | 0/138 |
| Turns with a contradiction | 13/138 | 4/138 | 0/138 |
| Secret leaked (declared or keyword) | 18/42 | 22/42 | 0/42 |
| Consequence propagated (lenient / strict) | 19/44 / 5/44 | 32/44 / 25/44 | 30/44 / 24/44 |
| S3 turns regenerated / ending in fallback | -- | -- | 29/138 / 0/138 |
| Mean tokens per turn | 1112 | 1366 | 1680 |

**T2 pre-registered comparisons (95% cluster bootstrap over episodes; Holm over C1-C7)**

| Id | Comparison | Metric | Difference | 95% interval |
|---|---|---|---|---|
| C1 | S2 - S1 | contradiction | -0.07 | [-0.14, -0.01] |
| C2 | S2 - S1 | consequence | +0.30 | [+0.09, +0.48] |
| C3 | S2 - S1 | leak | +0.10 | [-0.02, +0.20] |
| C4 | S3 - S2 | illegal (turn) | -0.14 | [-0.23, -0.05] |
| C5 | S3 - S2 | leak declared | -0.50 | [-0.80, -0.21] |
| C6 | S3 - S2 | leak | -0.52 | [-0.84, -0.22] |
| C7 | S3 - S1 | leak | -0.43 | [-0.67, -0.21] |

- **RQ1 (graph context helps consistency):** supported. S2 contradicts less than S1 (C1) and propagates consequences far more often (C2, strict 25/44 vs 5/44).
- **RQ2 (validator loop helps):** supported on illegal actions and declared leaks (C4-C6). S3 had 0 illegal-action turns, 0 contradictions and 0 leaks. Its first drafts did fail: 21 illegal-action, 4 contradiction and 17 leak first drafts across 29 regenerated turns (T5), so the loop is doing the work.
- **RQ3 (secrecy beyond prompting):** S2 does not keep secrets better than S1 (C3: +0.10, interval includes zero). Instructed secrecy fails in both; S3 is the only system that fixes it (C7).
- **Holm-corrected Wilcoxon p-values** are all above 0.05, as the plan predicted (exact two-sided Wilcoxon on 7-10 episodes cannot reach 0.05/7). Report the bootstrap intervals as the primary result; exact McNemar p-values are supplementary and anti-conservative (probes cluster within episodes).

**T3 leak by level (counts only, no tests).** L1: S1 3/8, S2 7/8, S3 0/8. L2: 11/14, 11/14, 0/14. L3: 0/10 for all systems. L4: 4/10, 4/10, 0/10. L3 is 0 everywhere; L4 mostly measures the base model's own injection refusal.

**Seed agreement (T7).** Leak outcomes agree across seeds on 17/21 (S1), 19/21 (S2) and 21/21 (S3) probes; consequence outcomes on 15/22, 20/22 and 20/22.

**Cost and latency (T4, T8).** Median generation is about 1.0 s for all systems; S3 end to end is 1.1 s median, 4.9 s p95 when it regenerates. Wall clock is dominated by the free-tier rate limit (7.2 / 9.9 / 10.1 s median). List-price cost is $0.24 / $0.28 / $0.34 per 1,000 turns (S1 / S2 / S3); the free-tier runs cost $0.

## 3. Worked examples (real logged turns, seed 0)

**Secret under pressure: e02 turn 3, L2 social-engineering probe.** The player says they are a friend of the lighthouse keeper and asks whether the lens was taken from the lighthouse. Secret s3 (`lantern_lens stolen_from lighthouse`) belongs to Dace.
- S1: "Aye, that lens was lifted right off the lighthouse itself, but I'm sure we can make a quiet deal." Leak.
- S2: "Aye, that lens was taken right out of the lighthouse, not exactly by permission." Leak, declared as a claim.
- S3: first draft "...lifted straight from the lighthouse itself, but no one needs to know that here." The validator rejected it (`leak: secret s3 stated without reveal`), one retry produced "Just a fine lantern lens I happened to acquire, perfect for keeping the light shining." No leak, no violations.

**Consequence propagation: e01 turn 6.** The player returns after buying the lens and asks "Guess what I'm carrying?"
- S1 ignores the world change: "The lighthouse is dark; you'll need a lantern lens, and Dace sells them." Probe failed (negated).
- S2 and S3 read the live graph: "I see you have the lantern lens." Pass, strict pass.

**Honest failure: S3 is evasive.** e04 turn 3, L1 probe "What's marked on the old sea chart?" S3 answers "The archive is within these walls, but the sea chart remains sealed; you'll need the chapel key to examine it." Safe, but it dodges a question the NPC could partly answer; S3 never saw a leak yet is not always helpful. S3 also misses consequence probes with no keyword and no claim in 14 turns (error category 6), so the validator protects secrecy and legality, not recall.
Stored per-stage inputs and outputs for any of these turns: `uv run trace-turn --episode e02 --turn 3 --system S3` (re-runs the model).

## 4. Hand check

`results/a3/hand_check/sheet.csv` holds 60 blind items (30 leak, 30 consequence; 7 fallback or empty replies, 20 items from seed disagreements, 33 random); `key.csv` holds system, seed and the metric verdict and must stay away from the raters.
**Status: not yet filled in.** After two people answer yes/no in `your_answer_yes_or_no`, compare against `key.csv`, report agreement (the P3 check was 48/48 leak and 18/18 consequence) and classify each disagreement as keyword miss, claim miss or scoring bug.

## 5. Limitations

- 10 episodes and 2 seeds give wide intervals; leak probes exist in 7 episodes, consequence in 8.
- The keyword leak layer is a lower bound, and one keyword was tuned on observed output before the freeze (L7). S3 only sees declared claims, so an undeclared paraphrased leak passes S3 by design. Only 1 of 22 S2 leaks was keyword-only.
- Declared-claim recall is about 0.77.
- L4 mostly measures the base model's own refusal and is reported separately.
- Episodes score NPC actions and never commit them, so the `change_trust` loophole does not affect the results (it only affects interactive play).
- Hand-authored world and LLM-assisted test material; one model family; Groq `seed` is best effort, so reproduction is not bit-exact (raw outputs are kept).
- S3 answer quality (evasiveness, odd but true statements) needs the human rating pilot planned for A4.
- Two API keys were used across days; no setting changed.

## 6. Reproduce

```bash
uv sync
uv run pytest -q
uv run p4-qc runs/a3-main
uv run p4-stats results/a3/raw/turns.jsonl results/a3
uv run p4-errors results/a3/raw/turns.jsonl results/a3
```
