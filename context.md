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
| P2 Engine and proposal loop | not started |
| P3–P9 | out of scope for now |

## Environment

- Python 3.11+ (dev machine: 3.14). `pip install -r requirements.txt`.
- LLM: Groq API, key in `.env` as `GROQ_API_KEY` (gitignored, never commit).
- Model: `openai/gpt-oss-20b` (set `LW_MODEL` in `.env`). The key has no Llama
  models; available: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`.
- Structured output: `response_format={"type": "json_schema", "strict": true}`,
  verified working on `openai/gpt-oss-20b` on 2026-11-24.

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

## Open questions

- Huang, Kim, Mian preprints from the plan are not located yet.
- Leak levels L1–L4 are not defined in the plan; proposed definition in P2.
