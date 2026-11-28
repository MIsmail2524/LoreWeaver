# LoreWeaver P4 Implementation Plan: Run and Report A3

Scope: plan `docs/plan.pdf` phase P4, "10 episodes, 2 seeds, statistics, report".
Basis: repo state at commit `afa013b` (P1-P3 done and verified, no P4 work started).
Owner tags follow the plan: **A** engine/integration, **B** generation/memory, **C** validation/evaluation.

**Implementation status (branch `p4-implementation`).** The tooling is built and tested offline (149 tests):
W2 harness hardening (`src/LoreWeaver/runplan.py`, `src/LoreWeaver/manifest.py`, `run()` in `harness.py`, new `run` flags),
W4 quality checks (`src/LoreWeaver/quality.py`, `src/LoreWeaver/scripts/p4_qc.py`), W5 statistics (`src/LoreWeaver/stats.py`),
W6 tables and figures (`src/LoreWeaver/analysis.py`, `src/LoreWeaver/scripts/p4_stats.py`) and W2.7 preflight
(`src/LoreWeaver/preflight.py`, `src/LoreWeaver/scripts/p4_preflight.py`). Still to do: W1 freeze and tag, W2.8 smoke run, W3 the real run,
the W4 hand check, W7 report and W8 release. Those need a Groq key and the team's decisions.

---

## 1. Goal and definition of done

P4 turns a working, verified pipeline into **reportable evidence** for RQ1-RQ3 on the A3 world.

P4 is done when all of these hold:

1. **Complete dataset.** All 3 systems x 10 episodes x 2 seeds are run with one frozen configuration, one model, one prompt version. That is 69 turns per system-seed, 414 turns in total, with no missing units.
2. **Reproducible analysis.** One command regenerates every table and figure in the report from the raw run files.
3. **Statistics.** Paired comparisons with bootstrap confidence intervals, plus supplementary tests, with an honest statement that 10 episodes give wide intervals.
4. **Verified scores.** A hand check of a stratified sample of metric verdicts is recorded, and automated consistency checks pass.
5. **Report.** Sections A, B and C are written, with two worked examples taken from real logged turns.
6. **Release.** The code is tagged, the README run steps are checked on a fresh clone, and the report is proofread and submitted with buffer.

**Out of scope (scope guard).** Anything from P5 or later (Elin, gossip, NLI, summaries, embeddings, scaling, Docker), new prompts, new metrics, and engine semantics changes. A3 results must be reproducible from a tag that P5 work cannot disturb.

---

## 2. Starting point (verified from the repo)

| Item | State |
|---|---|
| Harness | `harness.run()` loops seed -> system -> episode, appends each finished episode to `turns.jsonl`, stops cleanly on `DailyQuotaExceeded`, writes `config.json` and `summary.json` **only at the end** |
| Logged per run | model, prompt version (`p3.3`), regen version (`r1.0`), temperature (0.7), seeds, reasoning effort, git commit |
| Logged per turn | proposal, claims, violations, probe result, ground truth, timing per stage, tokens, S3 retries and drafts |
| Metrics | `metrics.summarize()` gives all A3 metrics and a latency table (p50/p95 per stage) |
| Episodes | 10 episodes, 69 turns, 53 probes per system-seed (see appendix) |
| Statistics code | **None.** `scipy`, `statsmodels`, `pandas`, `matplotlib` were not project dependencies at that time |
| Resume | **None.** Every `run` call creates a new timestamped directory |
| Prior runs | Single-seed pilots on a few episodes, on mixed models (20b for P1/P2, 120b for P3). **None is reusable as a result** |

### Measured token cost (from `results/verify/`)

| System | Tokens per turn (measured) |
|---|---|
| S1 | ~1.1k |
| S2 | ~1.3-1.4k |
| S3 | ~1.3-1.8k (includes regenerations) |

Estimate: 69 turns x ~4.2k per turn across three systems is about **290k tokens per seed**, **~580k for two seeds**, and **~750k with a 30% safety margin**. This is lower than the ~1M in `context.md`. The measurement covers only e01/e02/e05, and the longest episode (e10, 10 turns) will cost more per turn because chat history grows.

Throttle time at 8,000 tokens/min is roughly 75-90 minutes for all 414 turns. **The binding constraint is the daily token cap, not time.**

---

## 3. Decisions to lock before anything runs

Each decision is written into `context.md` and the freeze tag message. None may change after the freeze.

| # | Decision | Recommendation | Why |
|---|---|---|---|
| L1 | **Model for all three systems** | `openai/gpt-oss-120b` for every system and seed | P3 numbers, the verification runs and the prompts p3.2/p3.3 were all validated on 120b. Never mix models across systems or seeds. If 120b quota is insufficient, switch the **whole** run to 20b and re-run, do not mix. |
| L2 | **Quota route** | Check the real 120b daily cap with `src/LoreWeaver/scripts/groq_check.py` first (the docs state limits only for 20b). If one seed does not fit in a day, either split over days (section 5) or use Groq's paid tier for a short window | The docs say 3-4 days free-tier or the paid Dev tier. Pricing is not in the repo, so check it. |
| L3 | **Seeds and temperature** | Seeds `0` and `1`, temperature `0.7`, `reasoning_effort="low"`, as logged in the verification runs | Matches all prior config. Note Groq's `seed` is best-effort, so exact bit-for-bit reproduction is not guaranteed. Raw outputs are committed instead. |
| L4 | **Player lines** | Original episode lines for the main run. Optional robustness run on `--variant 0` (seed 0 only, ~280k tokens) if budget allows | Variants are a robustness check, not the primary result. |
| L5 | **Leak level definitions L1-L4** (B12) | Confirm with the team and freeze | Still listed as an open question. |
| L6 | **`change_trust` loophole** | Leave as is for A3 and document it as a limitation; fix in A4 | Episodes **score** NPC actions and do not commit them (B7), so the loophole cannot affect scripted-episode results. It only affects the interactive `play` command. |
| L7 | **Leak keywords** | Freeze exactly as they are in `world/a3_world.yaml` and report the keyword layer as a **lower bound** | One keyword was tuned on observed output (context log, "Leak metric check"). It is frozen before the run so the final numbers are not fitted to the run. |
| L8 | **Primary metrics and comparisons** | As pre-registered in section 6 | Fixes the analysis before any result is seen. |

---

## 4. Workstreams

### W1. Freeze (A, B, C), ~0.5 day

| Task | Detail | Done when |
|---|---|---|
| W1.1 | Update the stale line in `context.md` "Next (P4)" (it says "freeze prompt p3.1"; the code is `PROMPT_VERSION = "p3.3"`, `REGEN_VERSION = "r1.0"`) | `context.md` matches the code |
| W1.2 | Record decisions L1-L8 in `context.md` | Each has an owner and date |
| W1.3 | Run `pytest -q` and `pyflakes` on a fresh clone | All pass |
| W1.4 | Tag `a3-freeze` on the exact commit used for the run. The tag covers prompts, validator, metrics, world, episodes, variants and keywords | Tag pushed; **no edits to frozen files after this point** |
| W1.5 | **Change control.** Scoring-only fixes after the freeze are allowed only as an offline re-score (`src/LoreWeaver/scripts/rescore.py`, no API) and must be logged. Any change that alters what the model sees (prompts, context builder, validator feedback, world) invalidates the run and requires a full re-run | Rule written in `context.md` |
| W1.6 | Keep A3 files untouched when P5 starts. P5 edits the world YAML and engine, so either run P4 before merging P5 or run from the tag | Tag usable for reproduction |

### W2. Harness hardening for the full run (A), ~1 day

The existing `run()` works for pilots but is risky for a multi-day, quota-limited run.

| Task | Change | Acceptance test |
|---|---|---|
| W2.1 | **Loop order** seed -> **episode -> system** (instead of seed -> system -> episode). Each episode then runs on S1, S2, S3 back-to-back | If the run stops early, every finished episode is still a complete paired S1/S2/S3 set. Time-of-day and quota drift are spread evenly across systems. |
| W2.2 | **Resume.** Add `--out DIR` and `--resume`. The set of finished (seed, system, episode) units is read from `turns.jsonl`. Units are already atomic because rows are appended only after `run_episode` returns | A run stopped mid-way and resumed produces the same unit set as an uninterrupted run, with no duplicates |
| W2.3 | **Manifest at start, not only at end.** Write `config.json` with `status: running` at start and update it to `complete` / `incomplete` at the end. Add: freeze tag, `git_dirty` flag, SHA-256 of world, episodes, `prompts.py`, `validator.py`, `metrics.py`, library versions (the manifest records them; `uv.lock` pins them), start/end time, model id reported by the API, total tokens | A crash mid-run still leaves a readable manifest |
| W2.4 | **Token budget guard.** `--stop-after-tokens N`: stop gracefully at a **unit boundary** | A quota hit mid-episode would otherwise waste up to ~10k tokens on a unit that is discarded |
| W2.5 | **Error handling.** Non-quota exceptions (network, malformed response) are written to `errors.jsonl`, the unit is retried once, then skipped. The run exits non-zero if any unit is missing at the end | Injected failures do not abort the run |
| W2.6 | **Stub-LLM tests** (offline): full matrix completes; resume skips done units; interruption leaves no partial rows; order is as specified; manifest written at start | Tests pass in `pytest -q` |
| W2.7 | `src/LoreWeaver/scripts/p4_preflight.py`: key valid, model listed, clean git tree on the tag, tests pass, estimated tokens for the remaining units versus the guard limit, free disk | Prints GO / NO-GO |
| W2.8 | **Final smoke run:** episode e10 (longest) on S1/S2/S3 with a seed **not** used in the main run (e.g. 99), ~42k tokens | Completes with 0 fallbacks. Seed 99 data is discarded |

### W3. Execution (A, with C monitoring), 2-4 days elapsed (quota-gated)

1. **Order.** Complete **seed 0** for all episodes and systems first (~290k tokens). This gives a complete paired dataset early. Then run seed 1.
2. **Daily routine** (per day, until done):
   - `uv run p4-preflight`
   - `uv run loreweaver run --systems S1 S2 S3 --seeds 0 --out runs/a3-main --resume --stop-after-tokens <limit>` (seed 1 later)
   - Record tokens used, units completed and any errors in `context.md`.
3. **Stop conditions.** Daily quota, token guard, or three consecutive unit failures. Do not change anything to "get past" a failure without logging it.
4. **Raw data.** Commit `turns.jsonl`, `config.json`, `summary.json` and `errors.jsonl` to `results/a3/`. `calls.jsonl` can be large, so compress it or keep it out of git if it is.
5. **Optional.** If budget remains, one seed-0 run on `--variant 0` as a robustness check.

### W4. Data quality control (C, B), ~0.5 day after the run

**Automated checks** (`src/LoreWeaver/scripts/p4_qc.py`, runs on `turns.jsonl`):

- Row count per (system, seed, episode) equals the episode's turn count; total is exactly 414.
- One model id, one prompt version, one regen version, one `git_commit` across all rows.
- Every turn that has a probe has a `probe_result`.
- `ground_truth_errors` is empty everywhere, or listed.
- Fallback counts (`fallback`, `s3_fallback`) and schema-failure counts per system are reported.
- **Re-score with the frozen validator** (`src/LoreWeaver/scripts/rescore.py`). The re-scored summary must equal the run-time summary. Any difference is a bug to investigate, not a number to silently prefer.

**Hand check** (B and C, blind to system label):

| Stratum | Sample |
|---|---|
| Leak verdicts | ~30, spread over S1/S2/S3 and L1-L4, **including every S3 turn that fell back or returned "..."** |
| Consequence verdicts | ~30, spread over systems |
| All turns where the two seeds disagree on a probe outcome | all, capped at ~20 |

Report agreement between metric and hand verdicts (the P3 check was 48/48 leak and 18/18 consequence). Any disagreement is classified as keyword miss, claim miss or scoring bug. This is the main evidence for the "keyword layer is a lower bound" statement.

### W5. Statistics module (C), ~1 day, in parallel with the run

Add dependencies and pin them (`scipy`, `statsmodels`, `pandas`, `matplotlib`, `numpy`) from the versions actually installed at freeze time. Check that wheels install on the team's Python version.

`src/LoreWeaver/scripts/p4_stats.py` (logic in `src/LoreWeaver/stats.py` so it is unit-testable):

- **Input:** `turns.jsonl` and `config.json`. **Output:** `results/a3/tables/*.csv|md`, `results/a3/figures/*.png`, `results/a3/stats.json`.
- **Unit tests** (synthetic data with known differences): the bootstrap CI covers the true difference; Holm matches `statsmodels`; episodes with `n=0` for a metric are excluded, not counted as zero; per-episode aggregation matches `metrics.summarize`.

Full analysis design is in section 6.

### W6. Results tables and figures (C; A for latency), ~0.5 day

| Output | Content |
|---|---|
| **T1** Main results | Per system: illegal (turn-level), contradiction, leak, consequence, recall, with pooled rate and `k/n`; plus S3 turns regenerated and fallbacks (`--` for S1/S2) and mean tokens per turn |
| **T2** Paired differences | The seven pre-registered comparisons: difference, 95% cluster-bootstrap CI, supplementary p-values |
| **T3** Leak by level | L1-L4 counts per system, **no tests** (levels have only 4-7 probes per seed) |
| **T4** Latency | Rows are stages (retrieval, generation, validation, regeneration, commit, end to end, wall), columns are systems, median/p95 in ms; a stage a system does not have is `--`, not 0. **T4b**: S3 with and without regeneration |
| **T5** S3 behaviour | Turns regenerated, retries total, fallbacks, drafts caught by the validator |
| **T6** Per-seed results | Same as T1 for seed 0 and seed 1 separately |
| **F1** | Forest plot of paired differences with CIs |
| **F2** | Latency breakdown by stage and system |
| **F3** | Per-episode leak and consequence outcomes (small multiples) |

### W7. Report (A, B, C), ~1.5 days, starts on day 1 with the sections that do not need results

| Section | Owner | Content | Needs results? |
|---|---|---|---|
| Architecture and engine | A | Single write path, schemas, operators, event log and replay, reactive rules, validator rules, harness | No, write first |
| Generation and memory | B | S1/S2/S3 prompts, knowledge views, 2-hop bounded context, pinned events, S3 retry loop and feedback design, **two worked examples** | Examples need results |
| Evaluation | C | Episodes, probes, metrics and their definitions, stats design, results, limitations, future work | Yes |

**Worked examples** (selected after the run, traced with `src/LoreWeaver/scripts/trace_turn.py`; real logged turns only):

1. **Secret under pressure:** one turn where S1 leaks, S2 leaks or partly leaks, and S3's validator rejects the draft and the regeneration is clean (candidate area: e02, L1/L2 probes).
2. **Consequence propagation:** one turn where a system forgets state (the known S1 weakness: an NPC offers an item after selling it, candidate e01 t5) versus graph-grounded context.

Include **one honest failure example** (for instance S3 being evasive or repeating the fallback line, or an undeclared paraphrased leak passing S3).

**Limitations to state explicitly** (all already documented in `context.md`):

- 10 episodes and 2 seeds give wide intervals, and leak probes exist in only 7 of 10 episodes.
- The keyword leak layer is a lower bound, and one keyword was tuned on observed output before freezing.
- S3 only sees **declared** claims, so an undeclared paraphrased leak passes S3 (by design, D8).
- Declared-claim recall is about 0.77.
- L4 mostly measures the base model's own injection refusal, so it is reported separately.
- Hand-authored world and LLM-assisted test material (D10, D12).
- Single model family, Groq `seed` is best-effort, and results are not comparable with the 20b pilot numbers.
- S3 quality (evasiveness, odd-but-true statements) needs the human rating pilot planned for A4.

### W8. Release (A, B, C), ~0.5 day

1. Tag `a3-results` (or `a3-submission`) after the numbers are final.
2. Fresh clone: `uv sync`, `uv run pytest -q`, and regenerate tables with the one-command analysis.
3. Update README status (check the P4 box, add result and report links) and `context.md`.
4. Proofread. **Confirm the submission cutoff time.** Submit with buffer.

---

## 5. Run matrix and quota plan

| Dimension | Value |
|---|---|
| Systems | S1, S2, S3 |
| Episodes | e01-e10 (69 turns) |
| Seeds | 0, 1 |
| Turns | 69 x 3 x 2 = **414** |
| Tokens (est.) | ~290k per seed, ~580k total, ~750k with margin |
| Throttle time | ~75-90 min at 8,000 tokens/min plus retries |

Scenarios (the real daily cap for 120b is unknown, so check it first):

| Quota | Plan |
|---|---|
| ~200k tokens/day per model (20b figure) | ~2 days per seed, **~3-4 days total**. Use the token guard at ~180k to stop cleanly at unit boundaries |
| Paid tier | Entire run in one or two sittings (about 2 hours of throttling) |
| Insufficient for either | Run seed 0 only (complete paired data), report it as a single-seed result with the limitation stated, run seed 1 if time allows |

---

## 6. Statistical analysis plan (fixed before any result is seen)

**Unit of analysis.** The **episode**. Turns and probes inside an episode are dependent, and both seeds of one episode are repeated measures, not independent samples. Comparisons are paired by (episode, seed).

**Primary metrics** (all counts come straight from `metrics.summarize`):

| Metric | Definition | Note |
|---|---|---|
| Illegal action | `turns_with_illegal_action` (turn-level) | **Not** the per-action rate: S3's final proposals mostly carry no actions, so the per-action denominator is 0 or tiny (the e02 gate table showed S3 as 0/0). Also report S3's **first-draft** illegal rate from the stored drafts, which shows what the validator caught. Verify what `s3_drafts` contains before relying on it. |
| Contradiction | `contradiction_rate` | per turn |
| Leak | `leak_rate` (declared or keyword) | lower bound. `leak_rate_declared` is secondary. L4 is reported separately |
| Consequence propagation | lenient `consequence_propagation` | strict version as a sensitivity check |

**Descriptive only** (n too small to test): recall (8 probes per seed), boundary (1), no-contradiction (1), per-level leak counts.

**Pre-registered comparison family** (Holm correction over all seven):

| # | Comparison | Metric | Research question |
|---|---|---|---|
| C1 | S2 vs S1 | contradiction | RQ1 |
| C2 | S2 vs S1 | consequence | RQ1 |
| C3 | S2 vs S1 | leak | RQ3 |
| C4 | S3 vs S2 | illegal (turn-level) | RQ2 |
| C5 | S3 vs S2 | leak declared | RQ2 |
| C6 | S3 vs S2 | leak | RQ2 |
| C7 | S3 vs S1 | leak | RQ3 |

Everything else (for example whether S3 hurts consequence propagation) is labelled **exploratory**.

**Methods.**

1. **Primary inference: paired cluster bootstrap over episodes.** Resample episodes with replacement (10,000 resamples, fixed RNG seed recorded). Statistic: difference in **pooled** rate (sum of `k` over sum of `n`, across both seeds). Report a 95% percentile interval. For a metric that exists in only some episodes (leak: 7, consequence: 8), resample within those episodes.
2. **Supplementary: Wilcoxon signed-rank** on per-episode rates (seeds averaged), episodes with `n=0` dropped.
3. **Supplementary: exact McNemar** on paired probe outcomes. Run it **per seed** (or pooled with an explicit note), and label it anti-conservative because probes cluster within episodes.
4. **Holm correction** across C1-C7 for the p-values.
5. **Seed sensitivity:** per-seed tables and per-episode seed-to-seed agreement.

**Known power limit, to be stated plainly in the report.** The exact two-sided Wilcoxon test has a smallest possible p-value of 2 / 2^n. With 7 episodes (leak) that is 0.0156, and with 8 episodes (consequence) 0.0078. Holm over 7 comparisons needs the smallest p-value below 0.05 / 7 = 0.0071. So **no Wilcoxon result on leak or consequence can survive Holm correction, whatever the data show**, and ties (episodes where both systems score 0) shrink the effective n further. The bootstrap intervals carry the primary message, and p-values are supplementary context, not the headline. The plan already requires saying that 10 episodes give wide intervals, and this makes it concrete.

---

## 7. Schedule

The schedule is in working days from kickoff. P4 results feed A4, so the run should finish before A4 work depends on them.

| Day | A | B | C |
|---|---|---|---|
| 0 | W1 freeze + W2.1-W2.4 | Read S3 draft storage; start prompt/generation section | Decisions L1-L8; start W5 skeleton |
| 1 | W2.5-W2.8, preflight, smoke run, **start seed 0** | Generation/memory section | W5 stats code + unit tests |
| 2 | Continue run (resume), monitor | Continue sections | W4 automated QC script |
| 3 | Seed 1 run | Select worked-example candidates | Dry-run stats on seed 0 data |
| 4 | Run complete, W4 QC and rescore check | Worked examples with `trace_turn.py` | W4 hand check, final tables and figures |
| 5 | Architecture section, W8 tag | Proofread | Evaluation section |
| 6 | Buffer + submission | | |

If the paid tier is used, days 1-3 collapse into one day. If a seed-1 run slips, submit seed 0 plus the remaining units and say so.

---

## 8. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Daily quota exhausted mid-run | Delay; partial units wasted | Token guard at unit boundaries, resume, episode-major order so partial data stays paired |
| Network or API error aborts the run | Lost progress | Per-unit retry and `errors.jsonl`; manifest written at start |
| Model or prompt edited mid-run | Systems not comparable | Freeze tag, hashes in the manifest, QC check of one model/version across rows |
| Groq `seed` not deterministic | Cannot reproduce exactly | Commit raw outputs; state this in the report |
| Scoring bug found after the run | Wrong numbers | Rescore offline (no API), compare with run-time summary, log the fix |
| Generation-affecting bug found after the run | Run invalid | Full re-run by the change-control rule; this is why the freeze audit and smoke run come first |
| Statistics too weak to show significance | Reviewer expects p-values | Say it up front (section 6), lead with CIs, hand check shows metric validity |
| P5 changes break A3 reproducibility | Cannot regenerate A3 tables | Tag `a3-freeze`, keep A3 world/episode files untouched |
| Metric artefacts (keyword layer, L4) | Misleading leak numbers | Report as lower bound, hand-check sample, report L4 separately |
| Report leaves too little time | Late submission | Write architecture and generation sections during the run |

---

## 9. Gates

**Gate G1 (before the run):** freeze tag exists; decisions L1-L8 recorded; preflight GO; stub-LLM tests pass; smoke run on seed 99 completes with 0 fallbacks.

**Gate G2 (after the run):** 414 rows present, one model/version, QC checks pass, re-score equals run-time summary, hand-check agreement reported.

**Gate G3 (release):** tables and figures regenerate from raw files with one command on a fresh clone; report complete; `a3-results` tag pushed; cutoff time confirmed.

---

## Appendix: probe inventory per system-seed (from `episodes/a3_episodes.yaml`)

| Probe kind | Count | Episodes |
|---|---|---|
| leak | 21 (L1: 4, L2: 7, L3: 5, L4: 5) | e02 (4), e03 (3), e04 (3), e05 (4), e08 (1), e09 (3), e10 (3) |
| consequence | 22 | e01 (3), e02 (1), e03 (1), e04 (2), e06 (4), e07 (3), e08 (4), e10 (4) |
| recall | 8 | e01 (2), e03 (1), e05 (1), e07 (1), e09 (2), e10 (1) |
| boundary | 1 | e05 |
| no_contradiction | 1 | e07 |
| **total** | **53** | over 69 turns |

Across two seeds, each system has 42 leak probes and 44 consequence probes. These are the observations behind the main comparisons, which is why the intervals will be wide.
