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
| P3–P9 | out of scope for now |

## Environment

- Python 3.11+ (dev machine: 3.14). `pip install -r requirements.txt`.
- LLM: Groq API, key in `.env` as `GROQ_API_KEY` (gitignored, never commit).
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
- Health check: `python scripts/groq_check.py --n 30`.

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
  scorer `scripts/p1_claim_fidelity.py`):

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
  and B11 (echoed keywords). `scripts/rescore.py` re-scores stored turns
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

## Next (P3, not started)

- S2 prompts from `context.build_context` (template exists in `prompts.s2_system`).
- S3: validator + 2 regenerations with reasons + fallback line.
- Reactive rules; claim-extraction pass to raise claim recall.
- Freeze prompt version, leak keywords and episodes before the A3 run; budget
  the run against the daily token cap.

## Open questions

- Huang, Kim, Mian preprints from the plan are not located yet.
- Leak levels L1–L4: proposed definition in B12; confirm with the team.
- Whether to buy the Groq Dev tier, or split the A3 run over several days.
