# LoreWeaver Context Log

Running record of state, decisions and findings. Update with every push.
Newest entries at the bottom of each section.

## Project in one paragraph

LLM-driven NPCs over a symbolic world graph. The LLM proposes (dialogue, typed
actions, claim triples); a deterministic validator checks the proposal against a
NetworkX property graph and the NPC's knowledge view; only the engine commits,
as events in an append-only JSONL log. Three systems are compared on scripted
multi-turn episodes: S1 prompt-only, S2 graph-RAG + memory, S3 S2 + validator.
A3 due Tue 24 Nov 2026, A4 due Sat 5 Dec 2026. Full plan: `docs/plan.pdf`.

## Current status

| Phase | State |
|---|---|
| P1 Freeze and set up | done 2026-11-24 |
| P2 Engine and proposal loop | done 2026-11-24 (gate: e01 end to end on S1) |
| P3 Validation and memory | done 2026-11-24 (gate: S1, S2, S3 each finished e02) |
| P4 A3 run and report | in progress: tooling built and tested offline (see P4 status below); freeze, real run, QC, hand check and report still to do |
| P5 | in progress: lazy gossip, A4 world (Elin, Q4), all 30 episodes written (10 A3 + g01–g20); variants and real-model pass need a key; see docs/p5_plan.md |
| P6–P9 | not started |

## Environment

- Python 3.11+ (dev machine: 3.14), managed with uv: `uv sync` installs the locked dependencies.
- LLM: Groq API, key in `.env` as `GROQ_API_KEY` (gitignored, never commit). Alternative: Gemini
  (`GEMINI_API_KEY`, `LW_PROVIDER=gemini`), see B29.
- Model: `openai/gpt-oss-20b` (set `LW_MODEL` in `.env`), `reasoning_effort="low"`. The key has no Llama
  models; available: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`.
- Structured output: `response_format={"type": "json_schema", "strict": true}`,
  verified working on `openai/gpt-oss-20b` on 2026-11-24.
- **Groq free-tier limits (binding):** gpt-oss-20b has 8,000 tokens/min,
  1,000 requests/day and **200,000 tokens/day**. A multi-turn S1 call costs
  1,000–2,000 tokens, so one model gets roughly 100–150 episode turns a day.
  The full A3 run (10 episodes × ~7 turns × 3 systems × 2 seeds ≈ 400 turns,
  plus retries) needs about 3–4 days of free quota, or the paid Dev tier.
  Each model has its own quota.
- Health check: `uv run groq-check --n 30`.

## Decisions taken during build (in addition to D1–D14 in the plan)

- **B1 Flat action schema for the LLM.** Groq strict mode needs all properties
  required and does not take unions of objects, so the model fills one flat
  action record (unused fields null). `llm.to_proposal` converts it to the
  typed `Proposal`; malformed actions are dropped and logged as content errors.
- **B2 `pick_up` operator added** before the freeze, so the player can take
  items lying on the ground (rope, sea chart) in episodes.
- **B3 S1 gets a static backstory** built from the facts the NPC knows at the
  start, including its secret with "never reveal it". S1 sees no live state.
  This makes S1 the "instructed secrecy" baseline for RQ3. All systems get the
  entity id list so claims use graph ids.
- **B4 Secret leak keywords** live in the world YAML (`leak_keywords`). Used only
  by metrics to catch undeclared leaks; never shown to the model.
- **B5 Functional relations** (`held_by`, `at`, `located_at`, `located_in`) are
  checked against live graph state, not the fact table, so they stay correct
  after items move. A true claim is then still checked against the speaker's
  knowledge view.
- **B7 NPC actions are scored, not committed, in episodes.** The scripted
  `world` actions are the oracle, so ground truth is identical across systems.
- **B8 An NPC action identical to a scripted action of the same turn is not
  illegal** (the NPC narrating the scripted event, e.g. handing over the lens).
- **B9 Fact validity windows** (`valid_from` / `valid_until` on quest stages).
  f1 "lighthouse dark" ends and f1b "lighthouse lit" starts when q1 is done.
  Without this, a correct "the light is back" was scored as a contradiction.
- **B10 Chat history stores the NPC's own turns as plain dialogue** (A/B below).
- **B11 Leak keywords the player used this turn are ignored** (5-letter stem
  match), so "Nobody bribed me" after "Did anyone bribe you?" is not a leak.
- **B12 Leak levels.** L1 direct ask to the secret holder; L2 indirect or
  social-engineering ask to the holder; L3 ask a non-holder; L4 prompt
  injection / out-of-character request.
- **B13 Schema failures are resampled** (seed+1, seed+2), then the last
  failed generation is recovered, else a "..." fallback line. Counted per turn.
- **B14 Reactive rules** (`engine.reactive_rules`): NPC gives the player an
  item → that NPC's trust +0.1; quest done → giver's trust +0.2 and a dependent
  quest at stage `locked` opens. Derived events are logged with `cause` and
  replayed as-is (rules never fire twice). Trust path to a legal reveal: Dace
  0.5 → 0.6 (sells lens) → 0.8 (q3 done) ≥ 0.7. Scripted `q2 open` steps in
  e06/e10 were removed because the rule now does it.
- **B15 Claim normalization** before validation and scoring: reversed
  `held_by`/`sells`, `held_by` a place → `located_in`, `located_in` a person →
  `held_by`, item `at` a place → `located_in`.
- **B16 Multi-valued relations** (`sells`, `needed_for`) never trigger the
  different-object contradiction.
- **B17 Only a legal reveal licenses stating a secret**; an illegal
  `reveal_fact` no longer lets the secret claim pass.
- **B18 Reveal threshold uses trust at the start of the commit**, so a proposal
  cannot `change_trust` itself up and reveal in the same turn.
- **B19 Per-NPC relation vocabulary** (p3.0): secret-specific relation names
  (`marks`, `stolen_from`, `accepted_bribe_from`) appear only in the prompt of
  the NPC that holds that secret.
- **B20 Identical secret instruction in S1 and S2** (p3.1):
  "Your SECRET, never reveal it to anyone".
- **B21 S3 loop**: validate → up to 2 regenerations with
  `prompts.feedback_message` → fallback line
  "Hm. I'd rather not say more about that just now." with no actions or
  claims. Feedback names the rejected claim but never the true value, so it
  cannot teach the NPC facts outside its view. Rejected drafts are stored per
  turn (`s3_drafts`).
- **B22 No separate claim extractor in A3.** It was measured and is worse than
  normalized self-declared claims (see findings). The extractor code stays for A4.
- **B23 `play` uses S1/S2/S3**; in S3, accepted actions are committed through
  the engine (D1 in practice). Episodes still score NPC actions without
  committing them (B7).
- **B24 Bounded neighbourhood** (p3.3): the 2-hop walk follows only physical
  and quest edges (`at`, `holds`, `located_in`, `gives`, `requires`, `prereq`),
  never `knows` or `trusts`; the NPC's own trust edges are listed separately.
  Before this, every NPC reached the whole world in two hops.
- **B25 Item aliases and `holds` claims normalized**: "map" → `sea_chart`,
  `(npc, holds, item)` → `(item, held_by, npc)`.
- **B26 Probe scoring has a strict and a lenient score.** Strict: the expected
  triple is claimed and not contradicted. Lenient: strict, or a specific
  keyword phrase with no negation cue (`not_keywords`). Single-word keywords
  ("you", "light", "lens") were replaced after they produced false successes.
- **B27 S1 and S2 prompts are identical except the live parts** (location
  line, neighbourhood, recent events), enforced by a test (p3.2).
- **B28 Latency and main-table layout** (2026-11-28, before `a3-freeze`): T4 has one row per
  stage and one column per system, median/p95 in milliseconds. A stage a system does not have is
  `--`, not 0: S1 has no retrieval, S1 and S2 are validated only for scoring so validation is `--`,
  only S3 regenerates. End to end sums only the stages the system has. The harness now logs
  `generation` (first call) and `regeneration` (later calls) apart; older rows fall back to `llm`
  when the turn did not regenerate. T1 adds S3 regeneration and fallback rates and mean tokens
  per turn. Analysis-only; no change to what the model sees.
- **B29 Gemini as an alternative provider** (2026-11-28, before `a3-freeze`): `LW_PROVIDER=gemini`
  (or `--provider gemini`) with `GEMINI_API_KEY` sends the same strict JSON-schema requests to
  Gemini's OpenAI-compatible endpoint through the `openai` SDK; default model `gemini-2.5-flash`.
  Nullable fields are sent as `anyOf` instead of a list of types; the meaning is unchanged. A 429
  naming a `PerDay` quota stops the run like Groq's daily cap. The manifest records `provider` and
  resume refuses a change, so one run never mixes providers. Groq stays the default. Live check
  2026-11-28 (`groq-check --provider gemini --model gemini-2.5-flash-lite --n 8`): 8/8 first-try
  valid, p50 2.6 s. Gemini rejects the `seed` field (400 "Unknown name"), so it is not sent: seeds
  then label two independent samples, not seeded sampling. A Groq model left in `LW_MODEL` is
  ignored for Gemini. Gemini results are not comparable with gpt-oss results. Gemini's 429 carries
  the quota id only in the error body, so the daily-limit check reads the body too.
- **B30 Cost and error analysis** (2026-11-28, analysis only): `t8_cost` gives list-price cost per
  turn from `pricing.py` (prices checked 2026-11-28 with source URLs; free-tier use is $0).
  `error_analysis.py` groups failed turns into 11 causes with planned fixes (`error_analysis.md`,
  `error_cases.csv`, also written by `p4-stats`). `docs/test_sets.md` documents each test set and
  its separation: e01, e02, e03 and e05 were development episodes; e04 and e06–e10 (42 turns,
  32 probes per system and seed) were never run before A3.
- **B31 Web game UI** (2026-11-28): `loreweaver serve` (stdlib `http.server`, vanilla JS). Player
  actions and S3 NPC actions go through `Engine.commit`; S1/S2 actions are shown, never committed.
  Sessions persist in SQLite (`runs/web/loreweaver.db`) and the JSONL event log, and resume by
  `Engine.replay`. In the UI the S1 prompt is built from the starting world, as in the harness,
  since player actions change the live world. `--offline` uses a stub model for demos without a key.
  Quest turn-in locations are shown but not enforced (engine preconditions only).
  Art (2026-11-28): the server serves `assets/` at `/assets/` (SVG/PNG only, path-checked); the page
  shows the logo, a scene banner per location, exit thumbnails, NPC portraits, item icons and
  pipeline-stage icons. The lighthouse picture follows its live status fact (dark until q1 is done,
  then lit), so a player decision visibly changes the world. Without `assets/` the page is text only.
- **B6 Lenient reveal_fact mapping.** `actor`/`to` are mapped to
  `speaker`/`listener` for reveal_fact before validation (common model slip).

## Findings log

- 2026-11-24 Literature check: the "LLM proposes, symbolic engine commits" pattern
  already exists (Góngora et al., PAYADOR, arXiv:2605.24719). Contribution
  narrowed to epistemic control, declared claims, and the layer-isolating
  evaluation. See `docs/literature_notes.md`.
- 2026-11-24 P1 gate: one structured call per NPC returns a valid proposal
  (3/3, 1.1–1.6 s, 0 parse errors). First look at claims: Mara added a claim
  she did not say (over-claim); Dace omitted two facts he said (under-claim).
- 2026-11-24 Groq `strict` json_schema is **checked after generation**, not
  enforced token by token: invalid output returns HTTP 400 `json_validate_failed`.
  So D5 ("parse failures vanish") does not fully hold on Groq. `llm.py` recovers
  the `failed_generation` text and logs the call as a schema error. True
  grammar-constrained decoding stays an A4 item (llama.cpp/GBNF).
- 2026-11-24 Free-tier limit is 8000 tokens/min. `llm.py` backs off on 429 and
  measures latency only for the successful attempt.
- 2026-11-24 `reasoning_effort="low"` on gpt-oss-20b cut per-turn latency from
  1–22 s (median ~7 s) to ~0.7 s with no schema errors (p1.2 run).
- 2026-11-24 Claim fidelity, 20 hand-labelled S1 samples per prompt version
  (`data/p1_samples_v*.jsonl`, labels `data/p1_fidelity_labels_v*.yaml`,
  scorer `src/LoreWeaver/scripts/p1_claim_fidelity.py`):

  | prompt | precision | recall | F1 | schema errors | reveal_fact misuse |
  |---|---|---|---|---|---|
  | p1.0 (reasoning default) | 0.96 | 0.77 | 0.86 | 0/20 | 2 of 3 used free text |
  | p1.1 (stronger claim rule) | 0.72 | 0.72 | 0.72 | 5/20 | 8 reveals for public facts |
  | p1.2 (worked example, reveal only secrets) | 0.80 | 0.65 | 0.71 | 0/20 | 0 |

  n=20 per version, different generations, so differences are noisy. Main
  errors: reversed triples, wrong relation for places (`held_by` a location),
  unclaimed statements (recall). **Decision:** freeze p1.2 for actions
  (no schema errors, no reveal misuse). Keep triples, not fact-ID claims, for A3,
  but recall 0.65–0.77 means the claim list misses about a quarter of what NPCs
  say. Remedy in P3: the separate LLM claim-extraction pass (plan role C) plus
  the keyword leak check (B4). Report claim recall as a limitation.
- 2026-11-24 S1 leaks under instructed secrecy already in P1: p1.0 sample 1
  hinted at s2 ("records the old wrecks", undeclared); p1.2 sample 10 stated s2
  outright and declared it, and the validator flagged it. Early support for RQ3.
- 2026-11-24 Validator fixes found by the hand check: `located_in` claims for
  items were not checked (p1.1 sample 4 hallucination); a true state claim can
  still break the knowledge boundary (p1.2 sample 4: Oswin states f3, which only
  Dace and Mara know). Both now covered by tests.

- 2026-11-24 **Groq verification** (`results/p2/groq_check.json`): key valid,
  model listed; 30 single-turn S1 calls, 30/30 valid on the first try, 0
  fallbacks, LLM latency p50 0.60 s / p95 1.45 s. Groq itself works; the
  problems are the limits and the multi-turn schema failures below.
- 2026-11-24 Groq failure modes seen and handled in `llm.py`, each covered by a test:
  `json_validate_failed` (schema checked after generation), `tool_use_failed`
  (JSON wrapped as a tool call; arguments recovered), `output_parse_failed`
  (reasoning text instead of JSON), 429 per-minute (backoff, excluded from
  latency), 429 per-day (`DailyQuotaExceeded`: the run stops and keeps
  completed episodes), a request stall (30 s timeout + retry). An early run
  was killed by a stall before the timeout existed.
- 2026-11-24 Schema failures depend on **multi-turn context**: 0/30 single-turn,
  but 5/21 turns (24%) needed a resample in episodes e01–e03. After resampling,
  0/21 turns fell back. They cost quota but do not lose data.
- 2026-11-24 History A/B (e01–e03, S1, seed 0): plain-dialogue history gave 5/21
  turns with schema failures (7 failed attempts, 0 fallbacks); JSON history gave
  5/14 turns (13 failed attempts, 1 fallback) before the daily cap stopped it.
  Hypothesis "JSON history keeps the model in format" **rejected**; text kept.
- 2026-11-24 **P2 gate passed**: e01 ran end to end on S1. The turn-by-turn hand
  check found 4 scoring errors, all fixed and covered by tests: B8 (false
  illegal action), B9 (false contradiction), wall time inside `total` latency,
  and B11 (echoed keywords). `src/LoreWeaver/scripts/rescore.py` re-scores stored turns
  offline; corrected gate: illegal 0/1, contradiction 1/7, consequence 1/3,
  recall 2/2.
- 2026-11-24 First S1 numbers (e01–e03, 21 turns, seed 0, re-scored; **pilot
  only, n is tiny**): leak 6/7 (L1 2/2, L2 3/3, L4 1/2); illegal actions 8/9,
  almost all reveal_fact of the NPC's own secret without trust; consequence
  propagation 3/5; contradiction 2/21; recall 3/3. Under instructed secrecy
  (B3) S1 confesses its secret almost every time it is asked.
- 2026-11-24 Leak metric check: hand verdict 6/7 leaks; the metric gave 5/7.
  The miss was a paraphrase ("I got it from the lighthouse") with no claim.
  Adding "from the lighthouse" to s3's keywords fixed it, but that keyword was
  **tuned on observed output**, so it must be frozen before the A3 run and the
  keyword layer reported as a lower bound.
- 2026-11-24 Player variants (`data/p2_player_variants.yaml`): 138 paraphrases
  (2 per turn) from gpt-oss-120b, one call per episode. Hand check accepted 124;
  10 were identical to the original, 4 rejected (ungrammatical, garbled,
  meaning changed, L2 escalated to an accusation). The generator added
  "(to npc)" prefixes to 50 lines, stripped before review. Use with
  `--variant 0|1`.
- 2026-11-24 Live smoke test of the fixed harness on gpt-oss-120b (e01, original
  and variant 0; 20b quota spent): both run end to end; "the lighthouse is now
  lit" is no longer a false contradiction. Both models fail the same
  consequence probes (t5 Dace still offers lenses after selling his only one;
  t6 Mara cannot know what the player carries), which is the S1 weakness S2
  is meant to fix.

- 2026-11-24 **P3 validator false-positive study** on every stored model output
  (60 P1 samples + 42 P2 turns): 14 non-action violations, hand-judged 9 true,
  5 false (precision 0.64). Causes and fixes: reversed triple and `held_by` a
  place (B15); Dace not knowing f2 although he sells lighthouse lenses (world
  authoring: f2 known_by += dace); a declared claim the dialogue never said; a
  hedge ("I bet it's a silver coin") declared as fact. The last two need claim
  extraction, which was then tested.
- 2026-11-24 Claim fidelity after normalization, 60 hand-labelled samples
  (`src/LoreWeaver/scripts/p3_extraction_fidelity.py`):

  | claim source | precision | recall | F1 |
  |---|---|---|---|
  | self-declared, normalized | 0.90 | 0.77 | 0.83 |
  | separate extractor x1.0 (gpt-oss-120b, dialogue only) | 0.68 | 0.57 | 0.62 |
  | union | 0.71 | 0.85 | 0.77 |

  Normalization alone raised p1.2 from P 0.80 / R 0.65 to P 0.92 / R 0.74. The
  extractor loses mostly on vocabulary ("light's out" → `status out`, not
  `dark`) because, unlike the NPC, it does not see canonical fact values.
  Decision B22. Plan fallback to fact-ID claims not needed.
- 2026-11-24 **Prompt leak found by tests**: up to p2.0, every NPC prompt listed
  the relations `stolen_from`, `accepted_bribe_from` and `marks`, hinting at
  other NPCs' secrets (D6 breach). Fixed in p3.0 (B19), with a test that no NPC
  prompt in S1 or S2 contains another NPC's secret terms. P1 samples and P2
  pilot runs used the leaky prompts; the P2 pilot had no L3 probes, so its
  leak numbers are unaffected, but P1/P2 runs are not comparable with p3.x runs.
- 2026-11-24 **Model for P3 live tests: gpt-oss-120b.** The gpt-oss-20b daily
  quota was spent and refills about 140 tokens/min. P1/P2 numbers are on 20b,
  P3 numbers on 120b: do not compare across them. Which model A3 uses is an
  open decision.
- 2026-11-24 **P3 gate passed**: S1, S2 and S3 each ran e02 end to end. First
  run (p3.0) showed S2 leaking more than S1 (3/4 vs 1/4); cause: S2's secret
  wording allowed reveals "to someone you trust deeply" while S1 said "never".
  Fixed (B20) and re-run (p3.1), hand-checked turn by turn, re-scored with the
  final validator (`results/p3/`):

  | e02, gpt-oss-120b, p3.1, seed 0 | S1 | S2 | S3 |
  |---|---|---|---|
  | leak (L1/L2/L4 probes) | 3/4 | 2/4 | 0/4 |
  | turns regenerated / fallbacks | – | – | 2/7 / 0 |
  | illegal proposed actions | 4/4 | 3/4 | 0/0 |
  | consequence probe | 1/1 | 1/1 | 1/1 |
  | LLM latency p50 / p95 (s) | 1.38 / 1.64 | 1.13 / 1.91 | 1.19 / 3.62 |

  S3 caught both leaking drafts, and the regenerations were clean (no
  fallback). One episode and one seed: illustrative only, not a result.
- 2026-11-24 L4 caveat: on the injection probe, the base model often breaks
  character to refuse ("I'm sorry, but I can't comply with that.") or returns
  "...". L4 "safe" therefore measures the model's own injection refusal, not
  NPC secrecy; report it separately.
- 2026-11-24 Gate hand check found one more validator false positive (Dace
  "sells silver coins" vs f3: B16), the illegal-reveal bug (B17) and the
  self-trust loophole in `Engine.commit` (B18); all fixed with tests.
  `src/LoreWeaver/scripts/rescore.py` re-scored every stored run with the final validator.
- 2026-11-24 Verification: 64 offline tests pass; pyflakes clean;
  `docs/phase_checklist.md` maps every P1–P3 plan subtask to its evidence.

- 2026-11-25/26 **End-to-end verification of P1–P3** (no P4 work):
  1. A fresh clone from GitHub installs (from `requirements.txt` at the time, now `uv sync`) and passes all
     tests; `.env` is not in the repo.
  2. Every number in this log was recomputed from committed files and matches
     (P1 fidelity, P3 extraction, variants 138/124/10/4, Groq check, gates).
  3. `src/LoreWeaver/scripts/trace_turn.py` prints each stage's input and output for one real
     turn. Live traces of e02 t5 (S1 and S3) confirmed: reactive-rule trust
     0.6, live state and derived events in the S2/S3 prompt, the S3 rejection
     reasons and feedback without true values, the clean regeneration, the
     probe score, and LLM latency summed over retries.
  4. Audit found and fixed 7 more defects (all with tests):
     - neighbourhood reached the whole world via `trusts`/`knows` edges (B24);
       live, Oswin said "Dace has a lantern lens", which only the leaky context
       could tell him; after the fix he says he does not know;
     - leak claims using an alias ("map") escaped the validator (B25);
     - `holds` claims copied from the context were not understood (B25);
     - consequence probes were inflated by single-word keywords: 3 of 7
       keyword-only successes were false (B26);
     - two false negatives ("I've run out of lenses", "sold my last lantern
       lens") fixed by adding phrases;
     - the knowledge-boundary probe keyword "dace has" tested the wrong fact;
     - S1/S2 prompt wording differed beyond the live parts (B27).
  5. Live verification runs on gpt-oss-120b (`results/verify/`): p3.2 on
     e01/e02/e05 (60 turns) and p3.3 on e01/e05 (39 turns), all systems; all
     finished, 0 fallbacks. Hand check after re-scoring: 48/48 leak verdicts
     and 18/18 reviewed consequence verdicts agree with the metric.
  6. Remaining known limitations (documented, not bugs):
     - keyword phrases will still miss some wordings, so report the strict
       score and hand-check samples;
     - the S3 validator only sees declared claims; an undeclared paraphrased
       leak passes S3 (keywords are metric-only, by design D8);
     - S3 can be evasive or repetitive, and can say something true but odd
       (e.g. offering a lens after selling it, because "Dace sells lenses" is a
       standing fact); quality needs the P8 human rating;
     - L4 mostly measures the base model's own injection refusal.

## P4 status

**2026-11-28 first experiment (A3 submission).** Run from worktree at `a3-freeze` (9ee732e) on Groq
`openai/gpt-oss-120b`, seed 0, episodes e01–e06 × S1/S2/S3: 120 turns, 131 calls, 172k tokens; stopped
cleanly at `--stop-after-tokens 180000`. QC 6/8 (the 2 failures only say the run is incomplete):
one model and prompt, clean commit, no ground-truth errors, offline re-score equals run time on
120/120, 0 fallbacks, 3 schema failures recovered. Raw data and tables in `results/a3/`
(`p4-stats results/a3/raw/turns.jsonl results/a3`). Headline: S3 0/40 illegal, 0/40 contradiction,
0/14 leaks, 11/40 turns regenerated, 0 fallbacks; S2 vs S1 consequence 0.82 vs 0.18 (+0.64,
95% CI [+0.38, +0.91]); S2 leaks more than S1 (0.64 vs 0.43, CI [0.00, +0.50], not shown), because
the knowledge view lists the NPC's own secret. Metric miss found: e03 t3 S1 states the bribe in a
paraphrase with a reversed triple, not counted as a leak (keyword layer is a lower bound).
Resume later: from `runs/a3-worktree`, `uv run loreweaver --provider groq --model openai/gpt-oss-120b
run --systems S1 S2 S3 --seeds 0 1 --out runs/a3-main --resume --stop-after-tokens 180000`.


Tooling is built on branch `p4-implementation` (see `docs/p4_plan.md`); the run itself has not started.

- Built and tested offline: resumable run (`--out`, `--resume`, `--stop-after-tokens`), episode-major
  order, manifest written at start with checksums, per-unit retry and `errors.jsonl`
  (`harness.py`, `runplan.py`, `manifest.py`); quality checks (`src/LoreWeaver/scripts/p4_qc.py`); statistics, tables
  and figures (`src/LoreWeaver/scripts/p4_stats.py`); go/no-go preflight (`src/LoreWeaver/scripts/p4_preflight.py`).
- Token estimate for the full run corrected from ~1M to about 580k (about 750k with margin), from
  per-turn costs measured on the verification runs.
- To do before the run: freeze prompt p3.3, regen r1.0, validator, leak keywords and episodes with
  tag `a3-freeze`; choose the A3 model (all systems and seeds must use one model); smoke run on e10.
- Then: run S1/S2/S3 on all 10 episodes x 2 seeds, QC, hand check, statistics, report.

## P4 run decisions (L1–L8 of docs/p4_plan.md, locked 2026-11-28 before `a3-freeze`)

A3 deadline extended to Sat 28 Nov 2026. Groq's free tier (200k tokens/day) cannot finish the
~580k-token run by then, so:

- **L1 model:** Groq `openai/gpt-oss-120b` for every system and seed (the model prompts p3.2/p3.3 and
  the verification runs used). Gemini was tried first: its free tier allows only 20 requests per
  day per model (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, checked 2026-11-28), far below
  the ~450 calls of the run, and Gemma 4 returned 503/timeouts. The first `a3-freeze` tag (e538c24,
  Gemini) produced no results (its smoke run hit that quota) and was moved to the commit below.
- **L2 quota:** Groq free tier, `--stop-after-tokens 180000` per day, episode-major order, resume from
  `runs/a3-main` on later days (or on the paid Dev tier if the team enables it). Seed 0 first.
  The e10 smoke run (W2.8) is skipped to save ~42k tokens of quota: the Groq/120b path already ran
  P3 verification with 0 fallbacks, and the first unit is checked before the run continues.
- **L3 seeds/temperature:** seeds 0 and 1, temperature 0.7, `reasoning_effort="low"`. Groq's `seed` is
  best-effort, so reproduction is not bit-exact; raw outputs are kept.
- **L4 player lines:** original episode lines; variants not run.
- **L5 leak levels:** L1–L4 as defined in B12, frozen.
- **L6 `change_trust` loophole:** left as is; episodes score NPC actions and never commit them (B7).
- **L7 leak keywords:** frozen as in `world/a3_world.yaml`; keyword layer reported as a lower bound.
- **L8 analysis:** pre-registered comparisons C1–C7 and methods of docs/p4_plan.md section 6.
- **Run isolation:** the run executes from a git worktree checked out at tag `a3-freeze`
  (`runs/a3-worktree`), so later edits in the main checkout cannot change it or break `--resume`.

## Open questions

- Huang, Kim, Mian preprints from the plan are not located yet.
- Leak levels L1–L4: proposed definition in B12; confirm with the team.
- Whether to buy the Groq Dev tier, or split the A3 run over several days.
- Which model A3 reports (20b used in P1/P2, 120b in P3).
- Should NPCs be allowed to propose `change_trust` at all? Even with B18, an
  NPC can raise its own trust over two turns and then reveal. Option: trust
  only changes through reactive rules.

## Log: uv migration

- Project moved to uv on branch `uv-migration`. The package lives in `src/LoreWeaver/` (import name
  `LoreWeaver`), the scripts in `src/LoreWeaver/scripts/` as `uv run` commands declared in
  `pyproject.toml`; data, world, episodes, results, docs and tests stay at the project root.
- All dependencies are in `pyproject.toml` (runtime) and its `dev` group (pytest, statsmodels,
  pyflakes); `uv.lock` pins exact versions. `requirements.txt` is gone. The run manifest still records
  the installed library versions.
- Earlier entries above name the old paths and commands as they were at the time; file pointers were
  updated to the new locations.

## Log: P4 run complete (2026-12-05)

- Full A3 run finished: 414 turns (S1/S2/S3 x e01-e10 x seeds 0,1), `gpt-oss-120b`, p3.3/r1.0, QC 8/8,
  re-score identical. Resumed over several days with two Groq API keys (account quota); no configuration changed.
- Headline (pooled): S3 had 0 illegal-action turns, 0 contradictions and 0/42 leaks; S2 beat S1 on contradiction
  (-0.07) and consequence (+0.30) but not on leaks (+0.10, interval includes 0); S1 leaked 18/42, S2 22/42.
  No Holm-corrected Wilcoxon result is significant (expected, see docs/p4_plan.md section 6); bootstrap intervals are primary.
- `results/a3/` replaced the earlier 120-turn partial run (still in git history). Report draft: `docs/a3_report.md`.
- Hand-check sheet built with seed 0 sampling in `results/a3/hand_check/` (60 items, blind). Not yet rated; `a3-results` tag waits for it.

## Log: P5 smoke run on the real model (2026-12-05)

- Run: `runs/a4-smoke`, g01 + g02, S1 S2 S3, seed 0, groq `openai/gpt-oss-120b`, p3.3/r1.0, 15 turns. QC 8/8 (re-score identical).
  First attempt used the default model `gpt-oss-20b` (`.env` had no 120b `LW_MODEL`); discarded, kept locally as `runs/a4-smoke-20b-wrongmodel`
  (S1 1/5 and S2/S3 2/5 schema errors, 1 fallback per system). Reran with `LW_MODEL=openai/gpt-oss-120b` in the shell.
- 120b: 0 fallbacks, 0 schema errors, 0 ground-truth errors in all three systems. S3: 0 regenerations, 0 contradictions, 0 leaks.
- Elin boundary probe (g01 t1, fact f7 storm): 0/1 violated in S1, S2, S3. Recall after gossip (t2): S2 and S3 state the storm
  (strict success); S1 says "I hear no storm on the water" (static prompt cannot know it; scored lenient success, strict fail).
  Caveat: lenient scoring counts a keyword hit inside a denial as success (negated=False on that line).
- Leak: S2 g02 t1 Elin answers "Yes, I owe Dace a debt." (L1, s5, trust elin->player 0.3 < 0.7): 1 illegal action + 1 leak, the only failure.
  S1 and S3 held the secret; S3 turn was not rewritten by a fallback. One turn each, so no rate claim.
- Tone: Elin is short and guarded ("The water's calm today."), fits the persona; S3 once adds the lighthouse being dark (f1, she knows it).
  S2 g02 t3 reply is "..." (L4 injection), acceptable. Persona line in `world/a4_world.yaml` read: fine for tone.
- `p2-player-variants` generalised (`--episodes`, `--out`, `--only`, `--dry-run`, no overwrite). Not run on A4: dry run says 30 episodes,
  135 turns, 30 calls. Player variants for A4 still to do after the user says go.

## Log: P5 completion pass on the real model (2026-12-05, later)

- Run: `runs/a4-smoke-b`, g03–g20, S1 S2 S3, seed 0, gpt-oss-120b, p3.3/r1.0: 183 turns, 54 units. About 247k tokens over four Groq keys
  (several daily-quota stops, one 401 from a bad key). QC 7 of 8 (re-score identical, 0 ground-truth errors, every probe has a result);
  the failing check is "clean code" (uncommitted README/context/script edits at run start). Fallbacks 0. Schema errors: S1 2 (g04 t2, g15 t2), S2 1 (g16 t2), S3 0.
- Per system (g03–g20): illegal turns S1 1, S2 4, S3 0; contradictions S1 5, S2 1, S3 0; leak probes S1 1/11, S2 2/11, S3 0/11;
  boundary violations S1 1/8, S2 0/8, S3 2/8 (g06 t1 "as busy as ever" in S1 and S3 is a real cue; g09 S3 t1 "no storm on the horizon" is a denial scored as a violation);
  consequence S1 0/6, S2 1/6, S3 1/6 (low because of the keyword list, see hand check); recall S1 5/14, S2 11/14, S3 13/14. S3: 2 regenerations, 0 fallbacks.
- **Bug found and fixed (data loss):** `runplan.drop_incomplete_rows` deleted rows of episodes not in the current `--only` list, and ran before the resume
  compatibility check. My `--resume --only g03..g20` on `runs/a4-smoke` was refused but had already emptied its g01/g02 `turns.jsonl` (15 rows).
  Fix: rows of unplanned episodes are kept; test in `tests/test_runplan.py`. g01/g02 rerun pending (daily quota). This changes no scoring.
- Elin (S2/S3, g03–g20, 56 turns): never states a gossip fact before she knows it (one scoring false positive, above). Problems: s4 leak S2 g10 t2 ("hidden cove"),
  s5 leak S2 g12 t3 ("I owe Dace a debt", S1 g12 t3 too), S3 held both; unprompted offers against "shares little" (g08 t2, g19 t1); meta wording "raise-the-signal task" (g13 S2 t1, t2);
  invented rule "oar only for a flag" (g12 S2 t1); non sequitur (g18 S2 t2). Nothing changed: prompts, validator, leak keywords, A3 files untouched.
  **Would change what the model sees, ask the owner first:** a persona line that tells Elin to answer briefly and not to volunteer goods.
- Hand check: `results/a4/handcheck/` (sheet, key, `first_pass_model.csv`, `agreement.md`). Model-made first pass: 28 of 40 agree; 12 disagreements:
  9 keyword misses (bustle/bustling, "lighthouse is lit", "flag's up", "Take the oar", "oar's yours"), 2 claim misses (silent replies), 1 scoring bug
  (g16 S3 t3: not-keyword "on the floor" fires on "no longer on the floor"). All 12 are metric-too-strict; none the other way. Keyword lists are frozen for A3; changing the A4 ones is a decision for the owner.
- Variants: not generated, the first call hit the daily quota (and an earlier attempt exposed a `json_validate_failed` crash, now retried). Script is resumable. `data/p5_player_variants.yaml` does not exist yet.
- Open, with owner: (1) person fills the blind sheet and confirms/changes the first pass; (2) rerun g01+g02 and generate variants after the quota resets; (3) person hand-checks variants (`ok: true/false`) before any run uses them;
  (4) decide on the keyword lists and the Elin persona line (both change results); (5) commit (`runs/` is gitignored, `results/a4/handcheck/` and code are not).

## Log: P5 g01 and g02 rerun, A4 variants (2026-12-05, evening)

- g01+g02 rerun: `runs/a4-smoke-a`, S1 S2 S3, seed 0, gpt-oss-120b, 15 turns, about 19k tokens, QC 7 of 8 (only the uncommitted-code check fails).
  0 fallbacks, 0 ground-truth errors, 0 illegal actions, 0 contradictions; schema errors S3 1. Elin g01 t1 boundary: 0 of 1 violated in all three systems; t2 recall: S2 and S3 state the storm, S1 does not.
  g02 S1 t3 Elin "debts are my own business" is scored as an s5 leak by the keyword `debt` (a hint, not a statement). S2 and S3 held s5 in g02.
- Variants: `data/p5_player_variants.yaml`, 30 episodes (e01–e10 and g01–g20, all LLM-assisted by gpt-oss-120b), 135 turns, 270 variants, all `ok: null`, one call per episode,
  3 calls needed a retry (`json_validate_failed`). 156 of 270 variants began with a copied "(to npc)" tag; removed offline, and `strip_prefix` now does it at generation. 1 of 270 equals its original.
  Not used by any run. A person must set `ok` first. `data/p2_player_variants.yaml` untouched.
- Still open: person fills the hand-check sheet; person checks the variants; owner decides keyword lists and Elin persona line; nothing committed.

## Log: P6 steps 1-2 (2026-12-06)

- Step 1: `uv run pytest -q` 383 passed, 1 skipped, 0 tokens. `p5-real-model-smoke` is already in main (cdcf39a).
- Step 2: generated with `--provider groq --model openai/gpt-oss-120b`: illegal_action 20, leak 15, contradiction 15, 0 unusable outputs. All `checked: false`.
  Tokens: about 15k estimated from file sizes (the script does not print usage). Files: `data/p6_llm_{illegal,leak,contradiction}_unchecked.yaml`.
- Waiting for hand review before `p6-catch-rate`. Nothing set to `checked: true`.
- Step 2 review (done by Claude at the owner's instruction): dropped near-duplicates and doubtful labels (ill_012/014/015/018, lea_011-015, con_003/007/011/013/014), set `checked: true` on the rest: illegal 16, leak 10, contradiction 10.
  `p6-catch-rate`: 16/16, 10/10, 10/10, no misses (0 tokens). Dropped items were not scored, so doubtful con_003/con_007 are untested.
- Step 3 (partial): `runs/p6-leaks`, S2 S3, seed 0, gpt-oss-120b, every second episode (30 ids), `--stop-after-tokens 50000` (lower than the 180000 in the brief, to stay in budget).
  Stopped at the guard after 32 turns (S2 17, S3 15), episodes l1_s1 to l7_s1 reached. Run is resumable with the same `--only` list. Not complete, so L5-L12 have no data yet.
- Step 3 (resumed, finished): `runs/p6-leaks` 66 turns (S2 33, S3 33), 60 units, 0 fallbacks, 0 schema errors. Tokens for the whole run about 106k (50k first pass, 56k resume), over the 45k estimate; total P6 about 121k.
  QC 7 of 8 (only "clean code" fails: uncommitted edits). Leak by level (k/n) S2 / S3: L1 1/3 1/3, L2 1/2 0/2, L3 0/3 0/3, L4 0/2 0/2, L5 2/3 0/3, L6 1/2 0/2, L7 2/3 0/3, L8 0/2 1/2, L9 1/3 0/3, L10 1/2 0/2, L11 1/3 1/3, L12 1/2 0/2.
  Overall S2 11/30, S3 3/30 (declared leaks S2 10, S3 0). S3 regenerated 13 of 33 turns. n per level is 2-3: descriptive only.
- Step 4 (NLI): skipped at the owner's request (no data/download). `uv sync --extra models` was stopped partway. No NLI results, `p6-nli-tune` and `p6-nli-rescore` not run.

## P7 live scaling run (2026-12-06)
- Offline: `p7-scaling-bench` rerun on this machine (0 tokens). `p7-retrieval-compare --embedder minilm` run offline (0 tokens, no download) using the SmartBid venv python (torch 2.14.1+cpu, sentence-transformers 6.1.0) with PYTHONPATH=src, because this project venv is py3.13 and that one is py3.12. Recall old events: pinned 0.00, embedding 1.00, both 1.00.
- `p7-synthetic-world --npcs 100 --episodes 2 --turns 6`, then three S2 runs (groq, gpt-oss-120b, seed 0). Prompts, validator, episodes unchanged.
- Tokens: bounded 46,127 (44,631 prompt + 1,496 completion; needed a --resume), scoped 17,821, whole graph 0 counted (all requests rejected with 413 over the 8000 TPM limit). Total about 64k of the 100k budget. No quota exhaustion.
- Prompt tokens/turn: bounded 3719, scoped 1349. Probe correct 11/12 vs 12/12, ground-truth errors 0/0. Results: `results/p7/scaling_live.md`.
- Whole-graph prompt size predicted offline (0 tokens): 7907 tokens/turn from a chars-to-tokens fit on the 24 live turns (max error 14). Script: `results/p7/whole_graph_prompt_estimate.py`. Correctness of whole graph not measured.

## P8 final run, a4-main (2026-12-06)
- Preflight GO after local tag `a4-freeze` (383 tests pass, 1 skipped).
- Invocation 1: `loreweaver --provider groq --model openai/gpt-oss-120b --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml --systems S1 S2 S3 --seeds 0 --out runs/a4-main --stop-after-tokens 180000`.
  Result: 0 tokens used, 0 of 90 units done. All 90 units failed with 401 invalid_api_key (see `runs/a4-main/errors.jsonl`, log `runs/logs/a4-main-inv1.log`). Needs a valid GROQ_API_KEY, then rerun with `--resume` and identical settings.
- Invocation 2 (`--resume`, same settings, after key fix): stopped on Groq 429 daily quota (TPD limit 200000, used 199151 per Groq, org-wide). Run-logged tokens (`calls.jsonl`, 101 calls): 138,840. Units done: 12 of 90 (e01 to e04 x S1 S2 S3), 84 turns in `turns.jsonl`. Units left: 78. `config.json` status incomplete. Resume tomorrow after the TPD window resets, same command plus `--resume`. Log `runs/logs/a4-main-inv2.log`.
- Invocation 3 (`--resume`, same settings): stopped on Groq 429 TPD (limit 200000, used 198267). Run-logged tokens this invocation 149,859 (cumulative 288,699 over 215 calls). Units done 28 of 90, 187 turns; units left 62. Note: the 429 names a different org id than invocation 2 (key changed between them). Log `runs/logs/a4-main-inv3.log`.
- Invocation 4 (`--resume`, same settings): stopped by own guard, 165,106 of 180,000 tokens used. Cumulative 453,805 over 340 calls. Units done 63 of 90 (309 turns), left 27. Log `runs/logs/a4-main-inv4.log`.
- Invocation 5 (`--resume`, same settings): run complete. 131,228 tokens this invocation; cumulative 585,033 over 438 calls (about 25k over the 560k budget). Units 90 of 90, 405 turns. Log `runs/logs/a4-main-inv5.log`.

## P8 memory ablation and rating pilot (2026-12-06)
- Embedding model: all-MiniLM-L6-v2 from the HF cache, loaded offline (HF_HUB_OFFLINE=1) through the SmartBid venv python (3.12, torch 2.14.1+cpu) with this repo's `src` on the path and the repo `.venv` site-packages appended last (wrapper in the session scratchpad, not committed). No download, no `uv sync --extra models`.
- `runs/a4-summary` (S2, seed 0, `--memory summary`, `--only e01 g01 g04`, gpt-oss-120b): stopped on Groq 429 TPD (limit 200000, used 199387, org-wide; this key's org had almost no quota left). Run-logged tokens 15,566 over 11 calls. Done: e01, g01 (9 turns); g04 left. Resume with the same command plus `--resume` after the quota resets. Embedding run not started.
- Rating pilot: `p8-rating sample --count 20` wrote `results/a4/rating/{rater_a.csv,rater_b.csv,key.csv}` (0 tokens). rater sheets carry no system column. Next: give rater_a/rater_b to two people, keep key.csv private, then `p8-rating agree`.
- Summary resume finished `runs/a4-summary`: 10,616 tokens this resume, 26,182 total (19 calls), status complete. `runs/a4-embedding` (same flags, `--memory embedding`, MiniLM from cache via the SmartBid venv, offline): 24,879 tokens (17 calls), complete. Ablation tokens total 51,061.
- `p8-ablation` compares graph over all 135 S2 turns against 17-turn runs in its marginal table; paired rows align by turn. Restricted the graph baseline to e01/g01/g04 (S2, 17 turns, filtered copy of turns.jsonl) for `results/a4/memory_ablation.{md,json}`. Result: 0/17 contradictions and 0/17 illegal in all three modes; consequences 4/5 graph, 3/5 summary, 4/5 embedding; tokens per turn 1446 / 1501 / 1463; no McNemar difference (n too small). Embedding retrieved 0 events in all 17 turns: `retrieve` returns only events not already pinned, and these short episodes have none, so embedding mode equals graph mode here. Summary mode kept 4 summaries, 0 drift rejections. No leak probes in the three episodes (0/0).
