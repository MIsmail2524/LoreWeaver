# Phase Checklist (P1–P3)

Each subtask from `docs/plan.pdf`, with its state and the evidence in this repo.
Tests run offline with `pytest -q`; live checks used the Groq API.

## P1 Freeze and set up — gate: one valid proposal returned

| Owner | Subtask | State | Evidence |
|---|---|---|---|
| A | Repo, pinned requirements, folder layout, pytest run | done | `pyproject.toml` and `uv.lock` (was `requirements.txt` before the uv migration), `tests/` |
| A | Graph schema and Pydantic proposal schema (dialogue, actions, claim triples), frozen | done | `src/LoreWeaver/schemas.py`. Changes after the freeze, each logged in `context.md`: `pick_up` (B2), optional `Violation.claim` (P3) |
| A (GenAI) | One structured-output call returns a valid proposal | done | P1 gate in `context.md`: 3/3 NPCs valid; `src/LoreWeaver/scripts/groq_check.py` 30/30 first try |
| B (GenAI) | Persona prompts for Mara, Oswin, Dace; template taking a knowledge view | done | personas in `world/a3_world.yaml`; `prompts.s1_system`, `prompts.s2_system` |
| C | World YAML: 3 quests, ~10 facts, 3 secrets, 4 locations, 6 items | done | `world/a3_world.yaml` (+ f1b state variant); rules checked by `world.check_world` |
| C (GenAI) | 20 sample NPC outputs with claim triples; hand check of claim fidelity | done | 60 samples (3 prompt versions × 20), `data/p1_*`; scorer `src/LoreWeaver/scripts/p1_claim_fidelity.py` |

## P2 Engine and proposal loop — gate: one episode runs end to end on S1

| Owner | Subtask | State | Evidence |
|---|---|---|---|
| A | Operators with preconditions/effects for the 3 quests; patch applied only after checks | done | `engine.check_action`, `Engine.commit` (all-or-nothing); tests in `test_core.py` |
| A | JSONL event log with replay; test that replay rebuilds the same graph | done | `eventlog.py`, `Engine.replay`; `test_item_conservation_and_replay`, `test_replay_skips_half_written_line`, `test_reactive_rules_trust_and_unlock` |
| A (GenAI) | CLI loop and S1 baseline; time per stage | done | `cli.py play/run`; timing world/context/llm/validate/total/wall per turn |
| B | Context builder: knowledge view, 2-hop neighbourhood, last 10 pinned events | done | `context.py`; `test_context_hides_unknown_secrets`, `test_s2_prompt_reflects_live_state` |
| C | 10 episode scripts, 6–10 turns, ground truth after every turn | done | `episodes/a3_episodes.yaml`; `test_ground_truth_holds_every_turn[e01..e10]` |
| C (GenAI) | LLM player-turn variants, hand-checked | done | `data/p2_player_variants.yaml` (124/138 accepted); `--variant 0/1` |
| C | Metrics: illegal-action rate, contradiction rate, leak rate L1–L4, consequence propagation | done | `metrics.py`; tests in `test_episodes.py` |
| gate | One episode end to end on S1 | passed | `results/p2/gate_e01_S1_*` |

## P3 Validation and memory — gate: S1, S2, S3 each finish one episode

| Owner | Subtask | State | Evidence |
|---|---|---|---|
| A | Reactive rules: a committed event changes related edges (trust, quest stage) | done | `engine.reactive_rules` (gift +0.1 trust, quest done +0.2 trust, unlock dependent quest); derived events logged with `cause`, replay-safe; 3 tests |
| B (GenAI) | S2 prompts: knowledge view and pinned events in the persona prompt | done | `prompts.s2_system`; `test_s2_prompt_reflects_live_state`, `test_no_prompt_mentions_another_npcs_secret` |
| B (GenAI) | Regeneration prompt with validator errors: 2 retries, then safe fallback | done | `prompts.feedback_message` (never reveals true values), `harness.run_episode` S3 branch; `test_s3_*`, `test_feedback_never_reveals_true_value` |
| C | Deterministic validator: actions vs preconditions, claims vs graph and NPC view; fact-ID fallback if fidelity too low | done | `validator.py`; fidelity after normalization P 0.90 / R 0.77, so triples kept (fallback not needed) |
| C (GenAI) | Run validator on LLM outputs, find false positives, fix extraction prompt and rules | done | FP study in `context.md` (14 → 5 FP, then 1 more at the gate); claim normalization, multi-valued relations, legal-reveal fix, world authoring fix; extractor x1.0 measured (`src/LoreWeaver/scripts/p3_extraction_fidelity.py`) and not adopted |
| gate | S1, S2, S3 each finish one episode | passed | `results/p3/` |

## End-to-end verification (2026-11-25/26)

| Check | Result | Evidence |
|---|---|---|
| Fresh clone installs and passes tests | pass | `git clone` + `uv sync` + `uv run pytest` (was `pip install -r requirements.txt` + `pytest` before the uv migration) |
| Every number in `context.md` reproduces from committed files | pass | `src/LoreWeaver/scripts/p1_claim_fidelity.py`, `src/LoreWeaver/scripts/p3_extraction_fidelity.py`, `results/*` |
| Stage-by-stage input/output trace of a real turn | pass | `src/LoreWeaver/scripts/trace_turn.py` (S1 and S3, e02 t5) |
| Edge cases (all-or-nothing commit, trust clamp, bad actions, pinned window, bounded context) | pass | `tests/test_audit.py` |
| Live S1/S2/S3 runs, all probe kinds incl. L3 and boundary | pass | `results/verify/` (99 turns, 0 fallbacks) |
| Metric verdicts vs hand verdicts | 48/48 leak, 18/18 consequence | `context.md` findings |
